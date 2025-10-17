import os
import logging
import json
import psycopg2
import psycopg2.extras
from contextlib import contextmanager

class DBService:
    def __init__(self):
        self.dsn = os.getenv("PG_DSN")
        self.host = os.getenv("PG_HOST")
        self.port = int(os.getenv("PG_PORT", 5432)) if os.getenv("PG_PORT") else 5432
        self.database = os.getenv("PG_DATABASE", "postgres")
        self.user = os.getenv("PG_USER")
        self.password = os.getenv("PG_PASSWORD")

        if not self.dsn:
            if not all([self.host, self.user, self.password]):
                raise ValueError("Postgres connection environment variables not fully set. Provide PG_DSN or PG_HOST, PG_USER, PG_PASSWORD.")
            self._dsn = f"host={self.host} port={self.port} dbname={self.database} user={self.user} password={self.password}"
        else:
            self._dsn = self.dsn

    @contextmanager
    def _get_conn(self):
        conn = psycopg2.connect(self._dsn)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save_raw_extraction(self, filename, document_type, extracted_json):
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO raw_extraction (filename, document_type, extracted_at, raw_json)
                    VALUES (%s, %s, now(), %s)
                    RETURNING id
                """, (filename, document_type, json.dumps(extracted_json)))
                return cur.fetchone()[0]

    # Purchase order
    def save_purchase_order(self, filename, data, raw_extraction_id=None):
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                INSERT INTO purchase_orders (
                    filename, document_number, document_date, delivery_date, supplier_number, supplier_name,
                    supplier_address, quote_reference, project_reference, goods_recipient, telephone,
                    ship_to_address, bill_to_address, terms_of_delivery, terms_of_payment, raw_extraction_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """, (
                    filename,
                    data.get("Document Number"),
                    _to_date_or_none(data.get("Document Date")),
                    _to_date_or_none(data.get("Delivery date")),
                    data.get("Supplier Number"),
                    data.get("Supplier Name"),
                    data.get("Supplier Address"),
                    data.get("Quote Reference"),
                    data.get("Project Reference"),
                    data.get("Goods recipient"),
                    data.get("Telephone"),
                    data.get("Ship-to Address"),
                    data.get("Bill-to Address"),
                    data.get("Terms of Delivery"),
                    data.get("Terms of Payment"),
                    raw_extraction_id
                ))
                po_id = cur.fetchone()[0]

                items = data.get("items", [])
                if items:
                    vals = []
                    for idx, it in enumerate(items, start=1):
                        vals.append((
                            po_id,
                            it.get("Item", idx),
                            it.get("Material Number"),
                            it.get("Description"),
                            _to_numeric_or_none(it.get("Qty")),
                            it.get("UoM"),
                            _to_numeric_or_none(it.get("Price/Unit (EUR)")),
                            _to_numeric_or_none(it.get("Net Value (EUR)"))
                        ))
                    psycopg2.extras.execute_values(cur, """
                        INSERT INTO po_line_items (
                            purchase_order_id, item_no, material_number, description, quantity, uom, price_unit_eur, net_value_eur
                        ) VALUES %s
                    """, vals)
                return po_id

    # Invoice (commercial or FOC)
    def save_invoice(self, filename, data, invoice_type, raw_extraction_id=None):
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                INSERT INTO invoices (
                    filename, invoice_number, invoice_date, document_type, supplier_name, supplier_address,
                    shipping_point, supplier_vat_id, importer_name_bill_to, importer_address_bill_to,
                    importer_name_ship_to, importer_address_ship_to, your_order_number, date_of_supply,
                    incoterms, dispatch_note, total_invoice_amount, payment_conditions, total_net_weight,
                    total_gross_weight, declaration, invoice_type, line_items_json, raw_extraction_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """, (
                    filename,
                    data.get("Invoice No.") or data.get("invoice_number"),
                    _to_date_or_none(data.get("Invoice Date") or data.get("invoice_date")),
                    data.get("Document Type"),
                    data.get("Supplier Name") or data.get("supplier_name"),
                    data.get("Supplier Address") or data.get("supplier_address"),
                    data.get("Shipping point"),
                    data.get("Supplier VAT ID NO") or data.get("supplier_vat_number"),
                    data.get("Importer Name (Bill To)") or data.get("importer_name_bill_to"),
                    data.get("Importer Address (Bill To)") or data.get("importer_address_bill_to"),
                    data.get("Importer Name (Ship To)") or data.get("importer_name_ship_to"),
                    data.get("Importer Address (Ship To)") or data.get("importer_address_ship_to"),
                    data.get("Your Order Number") or data.get("your_order_number"),
                    _to_date_or_none(data.get("Date of Supply") or data.get("date_of_supply")),
                    data.get("Incoterms 2020") or data.get("incoterms_2020"),
                    data.get("Dispatch Note") or data.get("dispatch_note"),
                    _to_numeric_or_none(data.get("Total Invoice Amount") or data.get("total_amount")),
                    data.get("Payment Conditions") or data.get("payment_conditions"),
                    _to_numeric_or_none(data.get("Total Net Weight") or data.get("total_net_weight")),
                    _to_numeric_or_none(data.get("Total Gross Weight") or data.get("total_gross_weight")),
                    data.get("Declaration") or data.get("declaration"),
                    invoice_type,
                    json.dumps(data.get("items") or []),
                    raw_extraction_id
                ))
                invoice_id = cur.fetchone()[0]

                # normalized invoice line items (optional)
                items = data.get("items", [])
                if items:
                    vals = []
                    for idx, it in enumerate(items, start=1):
                        vals.append((
                            invoice_id,
                            it.get("Item No.", idx),
                            it.get("Bosch Partnumber"),
                            it.get("Material Description"),
                            it.get("Ctry Origin"),
                            _to_numeric_or_none(it.get("Quantity")),
                            _to_numeric_or_none(it.get("Unit Price")),
                            _to_numeric_or_none(it.get("Amount (EUR)")),
                            it.get("Customs Tariff No."),
                            _to_numeric_or_none(it.get("Net Weight (KG)"))
                        ))
                    psycopg2.extras.execute_values(cur, """
                        INSERT INTO invoice_line_items (
                          invoice_id, item_no, bosch_partnumber, material_description, country_origin,
                          quantity, unit_price, amount_eur, customs_tariff_no, net_weight_kg
                        ) VALUES %s
                    """, vals)
                return invoice_id

    # Proforma invoice (updated to your requested fields)
    def save_proforma_invoice(self, filename, data, raw_extraction_id=None):
        """
        Inserts proforma invoice master and normalized line items.
        Expected keys in `data` (snake_case):
        invoice_number, invoice_date, document_type,
        supplier_name, supplier_address, shipping_point, supplier_vat_number,
        importer_name_bill_to, importer_address_bill_to, importer_name_ship_to, importer_address_ship_to,
        your_order_number, date_of_supply, incoterms_2020, dispatch_note,
        total_invoice_amount, payment_conditions, total_net_weight, total_gross_weight,
        line_items (list of dicts)
        """
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO proforma_invoices (
                        invoice_number, invoice_date, document_type,
                        supplier_name, supplier_address, shipping_point, supplier_vat_number,
                        importer_name_bill_to, importer_address_bill_to, importer_name_ship_to, importer_address_ship_to,
                        your_order_number, date_of_supply, incoterms_2020, dispatch_note,
                        total_invoice_amount, payment_conditions, total_net_weight, total_gross_weight,
                        line_items, filename, raw_extraction_id
                    ) VALUES (
                        %s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,%s
                    ) RETURNING id
                """, (
                    data.get("invoice_number"),
                    _to_date_or_none(data.get("invoice_date")),
                    data.get("document_type"),
                    data.get("supplier_name"),
                    data.get("supplier_address"),
                    data.get("shipping_point"),
                    data.get("supplier_vat_number"),
                    data.get("importer_name_bill_to"),
                    data.get("importer_address_bill_to"),
                    data.get("importer_name_ship_to"),
                    data.get("importer_address_ship_to"),
                    data.get("your_order_number"),
                    _to_date_or_none(data.get("date_of_supply")),
                    data.get("incoterms_2020"),
                    data.get("dispatch_note"),
                    _to_numeric_or_none(data.get("total_invoice_amount")),
                    data.get("payment_conditions"),
                    _to_numeric_or_none(data.get("total_net_weight")),
                    _to_numeric_or_none(data.get("total_gross_weight")),
                    json.dumps(data.get("line_items") or []),
                    filename,
                    raw_extraction_id
                ))
                pfi_id = cur.fetchone()[0]

                # Insert normalized line items if present
                items = data.get("line_items") or data.get("items") or []
                if items:
                    vals = []
                    for idx, it in enumerate(items, start=1):
                        vals.append((
                            pfi_id,
                            it.get("Item No.", it.get("Item", idx)),
                            it.get("Bosch Partnumber"),
                            it.get("Material Description") or it.get("Description"),
                            it.get("Ctry Origin"),
                            _to_numeric_or_none(it.get("Quantity")),
                            _to_numeric_or_none(it.get("Unit Price") or it.get("UnitPrice")),
                            _to_numeric_or_none(it.get("Amount (EUR)") or it.get("Amount")),
                            it.get("Customs Tariff No."),
                            _to_numeric_or_none(it.get("Net Weight (KG)") or it.get("Net Weight"))
                        ))
                    psycopg2.extras.execute_values(cur, """
                        INSERT INTO proforma_line_items (
                          proforma_invoice_id, item_no, bosch_partnumber, material_description, country_origin,
                          quantity, unit_price, amount_eur, customs_tariff_no, net_weight_kg
                        ) VALUES %s
                    """, vals)
                return pfi_id

    def save_boe_checklist(self, filename, data, raw_extraction_id=None):
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                INSERT INTO boe_checklists (
                    filename, customs_station, iec_code, importer, importer_address, importer_gstin, ad_code,
                    cha, cha_aeo_no_role, hawb_no_date, country_of_origin, port_of_loading, nature_of_transaction,
                    end_use_information, invoice_no_date, invoice_value_usd, exchange_rate, assessable_value_inr,
                    gross_weight_kgs, supplier_name, ritc_cth, quantity_unit, cus_notification,
                    total_duty_payable, bond_code_type, iin_certificate_no, igcr_bond_no, section_48, green_channel,
                    first_check, under_svb, line_items_json, raw_extraction_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """, (
                    filename,
                    data.get("Customs Station"),
                    data.get("IEC Code"),
                    data.get("Importer (Consignee)"),
                    data.get("Importer Address"),
                    data.get("Importer GSTIN"),
                    data.get("AD Code"),
                    data.get("CHA (Customs House Agent)"),
                    data.get("CHA AEO No. & Role"),
                    data.get("HAWB No. & Date"),
                    data.get("Country of Origin/Cons."),
                    data.get("Port of Loading"),
                    data.get("Nature of Transaction"),
                    data.get("End Use Information"),
                    data.get("Invoice No. & Date"),
                    _to_numeric_or_none(data.get("Invoice Value (USD)")),
                    _to_numeric_or_none(data.get("Exchange Rate")),
                    _to_numeric_or_none(data.get("Assessable Value (INR)")),
                    _to_numeric_or_none(data.get("Gross Weight (KGS)")),
                    data.get("Supplier Name"),
                    data.get("RITC / CTH"),
                    data.get("Quantity & Unit"),
                    data.get("Cus. Notification"),
                    _to_numeric_or_none(data.get("Total Duty Payable")),
                    data.get("Bond Code/Type"),
                    data.get("IIN Certificate No."),
                    data.get("IGCR Bond no."),
                    data.get("Section 48"),
                    data.get("Green Channel"),
                    data.get("First Check"),
                    data.get("Under SVB"),
                    json.dumps(data.get("items") or []),
                    raw_extraction_id
                ))
                boe_id = cur.fetchone()[0]
                # optional boe line items...
                return boe_id

    def save_airway_bill(self, filename, data, raw_extraction_id=None):
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                INSERT INTO airway_bills (
                    filename, document_type, waybill_number, waybill_date, supplier_name, supplier_address,
                    contact_person, contact_number, importer_name, importer_address, importer_contact_person,
                    importer_contact_number, email, freight_ac, duty_ac, reference, custom_value,
                    declared_shipment_weight, declared_shipment_weight_uom, pieces, contents, line_items_json, raw_extraction_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING id
                """, (
                    filename,
                    data.get("Document Type"),
                    data.get("Waybill Number"),
                    _to_date_or_none(data.get("Waybill Date")),
                    data.get("Supplier name"),
                    data.get("Address"),
                    data.get("Contact person"),
                    data.get("Contact Number"),
                    data.get("Importer Name"),
                    data.get("Importer Address"),
                    data.get("Contact Person"),
                    data.get("Contact Number (Importer)"),
                    data.get("Email"),
                    data.get("Freight A/C"),
                    data.get("Duty A/C"),
                    data.get("Reference"),
                    _to_numeric_or_none(data.get("Custom Value")),
                    _to_numeric_or_none(data.get("Customer Declared Shipment Weight")),
                    data.get("Customer Declared Shipment Weight UOM"),
                    _to_int_or_none(data.get("Pieces")),
                    data.get("Contents"),
                    json.dumps(data.get("items") or []),
                    raw_extraction_id
                ))
                awb_id = cur.fetchone()[0]
                return awb_id

# Helper converters
def _to_date_or_none(value):
    if value is None or value == "":
        return None
    return value

def _to_numeric_or_none(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(',', '').replace('€','').strip())
    except Exception:
        return None

def _to_int_or_none(value):
    if value is None or value == "":
        return None
    try:
        return int(float(str(value).replace(',', '').strip()))
    except Exception:
        return None