import logging
import json
import os
from datetime import datetime
from .blob_service import BlobService
from .form_recognizer_service import FormRecognizerService
from .openai_service import OpenAIService
from .llm_extractor import LLMExtractor
from .db_service import DBService

class DocumentProcessor:
    def __init__(self):
        self.blob_service = BlobService()
        self.form_recognizer_service = FormRecognizerService()
        self.openai_service = OpenAIService()
        self.llm_extractor = LLMExtractor()
        self.db_service = DBService()
        try:
            self.llm_field_threshold = float(os.getenv("LLM_FIELD_CONFIDENCE_THRESHOLD", "0.6"))
        except Exception:
            self.llm_field_threshold = 0.6

    def process_document_from_blob(self, blob_name, blob_content):
        """
        End-to-end processing:
         - FR short text -> OpenAI classification
         - FR full extraction
         - save raw_extraction (classification + FR)
         - deterministic mapping for fields & tables
         - LLM fallback for missing fields
         - persist structured data to Postgres
         - store transformed JSON to blob storage
        """
        try:
            logging.info("Processing %s", blob_name)

            # 1) short text for classification
            doc_text = self.form_recognizer_service.extract_text_for_classification(blob_content)

            # 2) classification
            classification = self.openai_service.classify_document_with_openai(doc_text, blob_name)
            doc_type = classification.get("label", "unknown")
            logging.info("Doc classified as %s (conf=%s) fallback=%s", doc_type, classification.get("confidence"), classification.get("used_fallback"))

            # 3) full FR extraction
            fr = self.form_recognizer_service.extract_data_with_form_recognizer(blob_content, doc_type)

            # 4) save raw extraction (classification + FR)
            raw_payload = {"classification": classification, "form_recognizer": fr}
            raw_id = None
            try:
                raw_id = self.db_service.save_raw_extraction(blob_name, doc_type, raw_payload)
                logging.info("Saved raw_extraction id=%s", raw_id)
            except Exception as ex:
                logging.error("Failed to save raw_extraction: %s", ex)

            # 5) map fields deterministically
            transformed = self._map_extracted_fields(doc_type, fr) or {}

            # 6) determine required fields per doc type
            required = self._required_fields_for_document_type(doc_type)

            # 7) build provenance from FR mapping
            field_sources = {}
            for f in required:
                v = transformed.get(f)
                if v in (None, "", [], {}):
                    field_sources[f] = {"value": None, "source": None, "confidence": 0.0}
                else:
                    field_sources[f] = {"value": v, "source": "form_recognizer", "confidence": 0.9}

            # 8) LLM fallback for missing fields
            missing = [f for f, meta in field_sources.items() if meta["value"] in (None, "")]
            if missing:
                logging.info("Missing fields detected, invoking LLM for: %s", missing)
                llm_out = self.llm_extractor.extract_fields_with_llm(fr, blob_name, missing)
                for f in missing:
                    val = llm_out.get(f)
                    if not val:
                        continue
                    if val.get("value") is not None and float(val.get("confidence", 0.0)) >= self.llm_field_threshold:
                        transformed[f] = val["value"]
                        field_sources[f] = {"value": val["value"], "source": "llm", "confidence": float(val.get("confidence", 0.0))}
                    else:
                        # keep whatever LLM provided but mark low confidence
                        field_sources[f] = {"value": val.get("value"), "source": "llm" if val.get("value") else None, "confidence": float(val.get("confidence", 0.0))}

            # 9) add metadata
            transformed["_field_sources"] = field_sources
            transformed["_classification"] = classification
            transformed["_raw_extraction_id"] = raw_id

            # 10) persist according to doc_type
            db_id = None
            try:
                if doc_type == "purchase_order":
                    db_id = self.db_service.save_purchase_order(blob_name, transformed, raw_extraction_id=raw_id)
                elif doc_type == "proforma_invoice":
                    db_id = self.db_service.save_proforma_invoice(blob_name, transformed, raw_extraction_id=raw_id)
                elif doc_type == "invoice":
                    # invoice_type heuristic (foc or commercial)
                    doc_type_field = transformed.get("Document Type","") or ""
                    invoice_type = "foc" if ("foc" in blob_name.lower() or "foc" in doc_type_field.lower()) else "commercial"
                    db_id = self.db_service.save_invoice(blob_name, transformed, invoice_type=invoice_type, raw_extraction_id=raw_id)
                elif doc_type == "bill_of_entry_checklist":
                    db_id = self.db_service.save_boe_checklist(blob_name, transformed, raw_extraction_id=raw_id)
                elif doc_type == "airway_bill":
                    db_id = self.db_service.save_airway_bill(blob_name, transformed, raw_extraction_id=raw_id)
                else:
                    logging.info("No DB persistence implemented for doc_type=%s", doc_type)
            except Exception as ex:
                logging.error("DB persistence failed: %s", ex)

            # 11) store transformed JSON in blob storage for audit
            try:
                storage_res = self.blob_service.store_results_as_json(blob_name, doc_type, transformed)
            except Exception as ex:
                logging.error("Failed to store transformed JSON: %s", ex)
                storage_res = {"status":"error", "error": str(ex)}

            result = {
                "filename": blob_name,
                "document_type": doc_type,
                "processed_at": datetime.now().isoformat(),
                "db_id": db_id,
                "raw_extraction_id": raw_id,
                "storage_result": storage_res,
                "success": True
            }
            logging.info("Processing finished for %s: db_id=%s raw_id=%s", blob_name, db_id, raw_id)
            return result

        except Exception as e:
            logging.exception("Unhandled error processing blob %s: %s", blob_name, e)
            try:
                self.store_error_result(blob_name, str(e))
            except Exception:
                logging.exception("Failed to store error result")
            return {"filename": blob_name, "error": str(e), "success": False}

    def store_error_result(self, blob_name, error_message):
        try:
            error_data = {
                "filename": blob_name,
                "error": error_message,
                "processed_at": datetime.now().isoformat(),
                "status": "failed"
            }
            self.blob_service.store_error_as_json(blob_name, error_data)
            logging.info("Stored error info for %s", blob_name)
        except Exception as ex:
            logging.error("Failed to store error info for %s: %s", blob_name, ex)

    def test_all_services(self):
        results = {"timestamp": datetime.now().isoformat(), "tests": {}}
        # Blob
        try:
            self.blob_service.test_connection(); results["tests"]["blob_storage"] = "Connected"
        except Exception as e:
            results["tests"]["blob_storage"] = f"Failed: {e}"
        # Form Recognizer
        try:
            self.form_recognizer_service.test_connection(); results["tests"]["form_recognizer"] = "Connected"
        except Exception as e:
            results["tests"]["form_recognizer"] = f"Failed: {e}"
        # OpenAI
        try:
            self.openai_service.test_connection(); results["tests"]["openai"] = "Connected"
        except Exception as e:
            results["tests"]["openai"] = f"Failed: {e}"
        # Postgres
        try:
            tmp = self.db_service.save_raw_extraction("healthcheck.txt", "health_check", {"ok": True, "ts": datetime.now().isoformat()})
            results["tests"]["postgres"] = f"Connected (raw_extraction id={tmp})"
        except Exception as e:
            results["tests"]["postgres"] = f"Failed: {e}"
        return results

    # required fields per document type (canonical keys used downstream)
    def _required_fields_for_document_type(self, document_type):
        if document_type == "purchase_order":
            return [
                "Document Number", "Document Date", "Delivery date", "Supplier Number",
                "Supplier Name", "Supplier Address", "Quote Reference", "Project Reference",
                "Goods recipient", "Telephone", "Ship-to Address", "Bill-to Address",
                "Terms of Delivery", "Terms of Payment", "items"
            ]
        if document_type == "invoice":
            return [
                "Invoice No.", "Invoice Date", "Document Type", "Supplier Name", "Supplier Address",
                "Shipping point", "Supplier VAT ID NO", "Importer Name (Bill To)", "Importer Address (Bill To)",
                "Importer Name (Ship To)", "Importer Address (Ship To)", "Your Order Number", "Date of Supply",
                "Incoterms 2020", "Dispatch Note", "Total Invoice Amount", "Payment Conditions",
                "Total Net Weight", "Total Gross Weight", "Declaration", "items"
            ]
        if document_type == "proforma_invoice":
            # snake_case canonical keys (match DBService.save_proforma_invoice)
            return [
                "invoice_number", "invoice_date", "document_type",
                "supplier_name", "supplier_address", "shipping_point", "supplier_vat_number",
                "importer_name_bill_to", "importer_address_bill_to", "importer_name_ship_to", "importer_address_ship_to",
                "your_order_number", "date_of_supply", "incoterms_2020", "dispatch_note",
                "total_invoice_amount", "payment_conditions", "total_net_weight", "total_gross_weight",
                "line_items"
            ]
        if document_type == "bill_of_entry_checklist":
            return [
                "Customs Station", "IEC Code", "Importer (Consignee)", "Importer Address", "Importer GSTIN",
                "AD Code", "CHA (Customs House Agent)", "CHA AEO No. & Role", "HAWB No. & Date",
                "Country of Origin/Cons.", "Port of Loading", "Nature of Transaction", "End Use Information",
                "Invoice No. & Date", "Invoice Value (USD)", "Exchange Rate", "Assessable Value (INR)",
                "Gross Weight (KGS)", "Supplier Name", "RITC / CTH", "Item Description", "Quantity & Unit",
                "Cus. Notification", "Total Duty Payable", "Bond Code/Type", "IIN Certificate No.",
                "IGCR Bond no.", "Section 48", "Green Channel", "First Check", "Under SVB", "items"
            ]
        if document_type == "airway_bill":
            return [
                "Document Type", "Waybill Number", "Waybill Date", "Supplier name", "Address",
                "Contact person", "Contact Number", "Importer Name", "Importer Address", "Email",
                "Freight A/C", "Duty A/C", "Reference", "Custom Value", "Customer Declared Shipment Weight",
                "Customer Declared Shipment Weight UOM", "Pieces", "Contents"
            ]
        return []

    def _map_extracted_fields(self, document_type, fr):
        """
        Conservative deterministic mapping from FR output to canonical keys.
        fr is expected to be dict with keys: fields (kv), tables, lines, content.
        """
        if not isinstance(fr, dict):
            return {}

        kv = fr.get("fields", {}) or {}
        tables = fr.get("tables", []) or []
        lines = fr.get("lines", []) or []
        content = fr.get("content", "") or ""

        def find(k_candidates):
            if not kv:
                return None
            for k, v in kv.items():
                kn = k.lower()
                for c in k_candidates:
                    if c.lower() in kn:
                        return v
            return None

        def search_lines(keywords, first_only=True):
            kl = [k.lower() for k in keywords]
            matches = []
            for ln in lines[:400]:
                lnl = ln.lower()
                for k in kl:
                    if k in lnl:
                        matches.append(ln)
                        if first_only:
                            return ln
            return matches[0] if matches else None

        def extract_tables_as_items_local(tables_input):
            if not tables_input:
                return []
            if isinstance(tables_input, list) and tables_input and isinstance(tables_input[0], dict) and "cells" not in tables_input[0]:
                return tables_input
            items_out = []
            for table in tables_input:
                try:
                    cells = table.get("cells", []) if isinstance(table, dict) else []
                    if not cells:
                        continue
                    max_row = max(c["row_index"] for c in cells)
                    max_col = max(c["column_index"] for c in cells)
                    grid = [[None for _ in range(max_col + 1)] for _ in range(max_row + 1)]
                    for c in cells:
                        r = c["row_index"]; ci = c["column_index"]
                        grid[r][ci] = c.get("content")
                    headers = [h if h is not None else f"col_{i}" for i, h in enumerate(grid[0])]
                    for r in range(1, len(grid)):
                        row = grid[r]
                        row_dict = {}
                        empty = True
                        for i, val in enumerate(row):
                            key = headers[i] if i < len(headers) else f"col_{i}"
                            if val is not None and str(val).strip() != "":
                                empty = False
                            row_dict[key] = val
                        if not empty:
                            items_out.append(row_dict)
                except Exception:
                    items_out.append(table)
            return items_out

        # Purchase Order mapping
        if document_type == "purchase_order":
            out = {}
            out["Document Number"] = find(["Purchase Order", "Order No", "Document Number"]) or search_lines(["purchase order", "order no"])
            out["Document Date"] = find(["Date", "Document Date", "Order Date"]) or search_lines(["date"])
            out["Delivery date"] = find(["Delivery", "Delivery Date"]) or search_lines(["delivery"])
            out["Supplier Number"] = find(["Supplier Number", "Vendor No", "Vendor Number"])
            out["Supplier Name"] = find(["Supplier", "Vendor", "Seller", "From"])
            out["Supplier Address"] = find(["Supplier Address", "Address", "Vendor Address"])
            out["Quote Reference"] = find(["Quote", "Quote Reference"])
            out["Project Reference"] = find(["Project", "Project Reference"])
            out["Goods recipient"] = find(["Goods recipient", "Goods Recipient", "Ship To", "Deliver To"])
            out["Telephone"] = find(["Telephone", "Phone", "Tel"])
            out["Ship-to Address"] = find(["Ship-to", "Ship To", "Ship To Address"])
            out["Bill-to Address"] = find(["Bill-to", "Bill To", "Bill To Address"])
            out["Terms of Delivery"] = find(["Terms of Delivery", "Delivery Terms"])
            out["Terms of Payment"] = find(["Terms of Payment", "Payment Terms"])
            out["items"] = extract_tables_as_items_local(tables)
            return out

        # Invoice mapping (commercial or FOC)
        if document_type == "invoice":
            out = {}
            out["Invoice No."] = find(["Invoice No", "Invoice Number", "Invoice #", "Invoice"]) or search_lines(["invoice no", "invoice number"])
            out["Invoice Date"] = find(["Invoice Date", "Date"]) or search_lines(["date"])
            out["Document Type"] = find(["Document Type"])
            out["Supplier Name"] = find(["Supplier", "Vendor", "Seller"])
            out["Supplier Address"] = find(["Supplier Address", "Address"])
            out["Shipping point"] = find(["Shipping point", "Shipping Point"])
            out["Supplier VAT ID NO"] = find(["VAT", "VAT ID", "Supplier VAT", "VAT No"])
            out["Importer Name (Bill To)"] = find(["Bill To", "Invoice To", "Importer", "Consignee"])
            out["Importer Address (Bill To)"] = find(["Bill To Address", "Invoice To Address", "Importer Address"])
            out["Importer Name (Ship To)"] = find(["Ship To", "Deliver To"])
            out["Importer Address (Ship To)"] = find(["Ship To Address", "Delivery Address"])
            out["Your Order Number"] = find(["Your Order Number", "Order No", "PO Number"])
            out["Date of Supply"] = find(["Date of Supply", "Supply Date"])
            out["Incoterms 2020"] = find(["Incoterms", "Incoterms 2020"])
            out["Dispatch Note"] = find(["Dispatch Note"])
            out["Total Invoice Amount"] = find(["Total", "Invoice Total", "Total Invoice Amount", "Amount Due"])
            out["Payment Conditions"] = find(["Payment Conditions", "Payment Terms"])
            out["Total Net Weight"] = find(["Total Net Weight", "Net Weight"])
            out["Total Gross Weight"] = find(["Total Gross Weight", "Gross Weight"])
            out["Declaration"] = find(["Declaration"])
            out["items"] = extract_tables_as_items_local(tables)
            return out

        # Proforma invoice mapping (use snake_case canonical names as DB expects)
        if document_type == "proforma_invoice":
            mapped = {}
            mapped["invoice_number"] = find(["Proforma Invoice", "Proforma No", "Invoice No", "Invoice Number"]) or search_lines(["proforma invoice", "proforma no", "invoice no"])
            mapped["invoice_date"] = find(["Date", "Invoice Date", "Proforma Date"]) or search_lines(["date"])
            mapped["document_type"] = find(["Document Type"]) or "PRO FORMA INVOICE"
            mapped["supplier_name"] = find(["Supplier", "Seller", "Vendor", "From"])
            mapped["supplier_address"] = find(["Supplier Address", "Address", "Vendor Address"])
            mapped["shipping_point"] = find(["Shipping point", "Shipping Point"])
            mapped["supplier_vat_number"] = find(["VAT", "VAT ID", "VAT Number", "VAT No"])
            mapped["importer_name_bill_to"] = find(["Bill To", "Invoice To", "Sold To", "Consignee"])
            mapped["importer_address_bill_to"] = find(["Bill To Address", "Invoice To Address"])
            mapped["importer_name_ship_to"] = find(["Ship To", "Deliver To"])
            mapped["importer_address_ship_to"] = find(["Ship To Address", "Delivery Address"])
            mapped["your_order_number"] = find(["Your Order Number", "Order No", "PO Number"])
            mapped["date_of_supply"] = find(["Date of Supply", "Supply Date"])
            mapped["incoterms_2020"] = find(["Incoterms", "Incoterms 2020"])
            mapped["dispatch_note"] = find(["Dispatch Note"])
            mapped["total_invoice_amount"] = find(["Total Amount", "Amount", "Grand Total", "Total"]) or search_lines(["total"])
            mapped["payment_conditions"] = find(["Payment Terms", "Payment Conditions"])
            mapped["total_net_weight"] = find(["Total Net Weight", "Net Weight"])
            mapped["total_gross_weight"] = find(["Total Gross Weight", "Gross Weight"])
            # map table rows to line_items (DB expects keys like Item No., Bosch Partnumber etc.)
            mapped["line_items"] = extract_tables_as_items_local(tables) or []
            # ensure all expected keys exist
            for k in [
                "invoice_number","invoice_date","document_type","supplier_name","supplier_address","shipping_point",
                "supplier_vat_number","importer_name_bill_to","importer_address_bill_to","importer_name_ship_to",
                "importer_address_ship_to","your_order_number","date_of_supply","incoterms_2020","dispatch_note",
                "total_invoice_amount","payment_conditions","total_net_weight","total_gross_weight","line_items"
            ]:
                if k not in mapped:
                    mapped[k] = None
            return mapped

        # Bill of entry checklist mapping
        if document_type == "bill_of_entry_checklist":
            out = {}
            out["Customs Station"] = find(["Customs Station"])
            out["IEC Code"] = find(["IEC"])
            out["Importer (Consignee)"] = find(["Importer", "Consignee"])
            out["Importer Address"] = find(["Importer Address"])
            out["Importer GSTIN"] = find(["GSTIN"])
            out["AD Code"] = find(["AD Code"])
            out["CHA (Customs House Agent)"] = find(["CHA", "Customs House Agent"])
            out["CHA AEO No. & Role"] = find(["AEO", "CHA AEO"])
            out["HAWB No. & Date"] = find(["HAWB", "House AWB"])
            out["Country of Origin/Cons."] = find(["Country of Origin", "Origin"])
            out["Port of Loading"] = find(["Port of Loading"])
            out["Nature of Transaction"] = find(["Nature of Transaction"])
            out["End Use Information"] = find(["End Use", "End Use Information"])
            out["Invoice No. & Date"] = find(["Invoice"])
            out["Invoice Value (USD)"] = find(["Invoice Value", "Value (USD)"])
            out["Exchange Rate"] = find(["Exchange Rate"])
            out["Assessable Value (INR)"] = find(["Assessable Value"])
            out["Gross Weight (KGS)"] = find(["Gross Weight", "Gross Weight (KGS)"])
            out["Supplier Name"] = find(["Supplier", "Vendor"])
            out["RITC / CTH"] = find(["RITC", "CTH"])
            out["Item Description"] = find(["Description", "Item Description"])
            out["Quantity & Unit"] = find(["Quantity", "Qty", "Quantity & Unit"])
            out["Cus. Notification"] = find(["Cus. Notification"])
            out["Total Duty Payable"] = find(["Total Duty Payable"])
            out["Bond Code/Type"] = find(["Bond Code", "Bond Type"])
            out["IIN Certificate No."] = find(["IIN"])
            out["IGCR Bond no."] = find(["IGCR Bond"])
            out["Section 48"] = find(["Section 48"])
            out["Green Channel"] = find(["Green Channel"])
            out["First Check"] = find(["First Check"])
            out["Under SVB"] = find(["Under SVB"])
            out["items"] = extract_tables_as_items_local(tables)
            return out

        # Airway bill mapping
        if document_type == "airway_bill":
            out = {}
            out["Document Type"] = find(["Waybill", "Airwaybill", "AWB", "Document Type"])
            out["Waybill Number"] = find(["Waybill Number", "Waybill", "AWB"])
            out["Waybill Date"] = find(["Waybill Date", "Date"])
            out["Supplier name"] = find(["Supplier", "Carrier", "Consignee"])
            out["Address"] = find(["Address"])
            out["Contact person"] = find(["Contact", "Contact person"])
            out["Contact Number"] = find(["Contact Number", "Phone", "Tel"])
            out["Importer Name"] = find(["Importer", "Consignee"])
            out["Importer Address"] = find(["Importer Address"])
            out["Email"] = find(["Email"])
            out["Freight A/C"] = find(["Freight A/C"])
            out["Duty A/C"] = find(["Duty A/C"])
            out["Reference"] = find(["Reference"])
            out["Custom Value"] = find(["Custom Value", "Declared Value"])
            out["Customer Declared Shipment Weight"] = find(["Weight", "Declared Weight"])
            out["Customer Declared Shipment Weight UOM"] = find(["UOM", "Unit"])
            out["Pieces"] = find(["Pieces", "Pcs"])
            out["Contents"] = find(["Contents", "Description"])
            out["items"] = extract_tables_as_items_local(tables)
            return out

        # default: return raw kv and tables
        return {"fields": kv, "tables": tables}
