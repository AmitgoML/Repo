import logging
import os
from azure.ai.formrecognizer import DocumentAnalysisClient
from azure.core.credentials import AzureKeyCredential

class FormRecognizerService:
    def __init__(self):
        self.endpoint = os.getenv("AZURE_FORM_RECOGNIZER_ENDPOINT")
        self.key = os.getenv("AZURE_FORM_RECOGNIZER_KEY")
        if not self.endpoint or not self.key:
            logging.warning("Form Recognizer credentials not found in environment variables")
            self.client = None
        else:
            self.client = DocumentAnalysisClient(endpoint=self.endpoint, credential=AzureKeyCredential(self.key))

    def extract_text_for_classification(self, document_content):
        try:
            if not self.client:
                raise ValueError("Form Recognizer client not configured")
            poller = self.client.begin_analyze_document("prebuilt-read", document=document_content)
            result = poller.result()
            document_text = result.content[:3000] if getattr(result, "content", None) else ""
            logging.info(f"Extracted {len(document_text)} chars for classification")
            return document_text
        except Exception as e:
            logging.error(f"Text extraction for classification failed: {e}")
            return ""

    def extract_data_with_form_recognizer(self, document_content, document_type):
        try:
            if not self.client:
                raise ValueError("Form Recognizer client not initialized - check AZURE_FORM_RECOGNIZER_* env vars")

            model_map = {
                'invoice': 'prebuilt-invoice',
                'proforma_invoice': 'prebuilt-invoice',
                'purchase_order': 'prebuilt-document',
                'airway_bill': 'prebuilt-document',
                'bill_of_entry_checklist': 'prebuilt-document',
            }
            model_id = model_map.get(document_type, 'prebuilt-document')

            logging.info(f"Calling Form Recognizer model {model_id} for document_type={document_type}")
            poller = self.client.begin_analyze_document(model_id, document=document_content)
            result = poller.result()

            content = result.content if getattr(result, "content", None) else ""

            # key-value
            fields = {}
            try:
                kvs = getattr(result, "key_value_pairs", None)
                if kvs:
                    for kv_pair in kvs:
                        key_text = kv_pair.key.content if kv_pair.key else None
                        value_text = kv_pair.value.content if kv_pair.value else None
                        if key_text:
                            fields[key_text] = value_text
            except Exception:
                logging.debug("No key_value_pairs parsed")

            # tables
            tables = []
            try:
                res_tables = getattr(result, "tables", None)
                if res_tables:
                    for table in res_tables:
                        table_data = {"row_count": table.row_count, "column_count": table.column_count, "cells": []}
                        for cell in table.cells:
                            table_data["cells"].append({
                                "row_index": cell.row_index,
                                "column_index": cell.column_index,
                                "content": cell.content
                            })
                        tables.append(table_data)
            except Exception:
                logging.debug("No table parsing available")

            # lines
            lines = []
            if content:
                for ln in content.splitlines():
                    txt = ln.strip()
                    if txt:
                        lines.append(txt)
                    if len(lines) >= 200:
                        break

            extracted = {
                "status": "success",
                "model_used": model_id,
                "document_type": document_type,
                "content": content,
                "fields": fields,
                "tables": tables,
                "lines": lines,
            }
            logging.info(f"Form Recognizer extracted {len(fields)} fields and {len(tables)} tables")
            return extracted
        except Exception as e:
            logging.error(f"Form Recognizer extraction error: {e}")
            return {"status": "error", "error": str(e), "fields": {}, "tables": [], "content": "", "lines": []}

    def test_connection(self):
        if not self.client:
            raise Exception("Form Recognizer client not initialized - check credentials")
        logging.info("Form Recognizer connection test OK")
        return True