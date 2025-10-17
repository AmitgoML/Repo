import logging
import os
import json
from .utils import classify_by_filename

try:
    import openai
except ImportError:
    logging.error("OpenAI package not found. Add openai to requirements.")
    openai = None

class OpenAIService:
    def __init__(self):
        self.api_key = os.getenv("AZURE_OPENAI_KEY") or os.getenv("OPENAI_API_KEY")
        self.api_base = os.getenv("AZURE_OPENAI_ENDPOINT")
        self.deployment_name = os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-4")
        self.api_version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-15-preview")
        try:
            self.classification_confidence_threshold = float(os.getenv("CLASSIFICATION_CONFIDENCE_THRESHOLD", "0.6"))
        except Exception:
            self.classification_confidence_threshold = 0.6

        if self.api_base and self.api_key and openai:
            openai.api_type = "azure"
            openai.api_base = self.api_base
            openai.api_version = self.api_version
            openai.api_key = self.api_key

    def call_chat_completion(self, prompt, max_tokens=700, temperature=0.0):
        """
        Generic wrapper that returns {"text": <string>, "raw": <resp>}
        """
        if not openai or not self.api_key or not self.api_base:
            raise Exception("OpenAI client not configured or package missing")
        try:
            resp = openai.ChatCompletion.create(
                engine=self.deployment_name,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=max_tokens,
                temperature=temperature
            )
            try:
                model_text = resp.choices[0].message['content'].strip()
            except Exception:
                model_text = getattr(resp.choices[0], 'text', '') or ''
            return {"text": model_text, "raw": resp}
        except Exception as e:
            logging.error(f"OpenAI call failed: {e}")
            raise

    def classify_document_with_openai(self, document_text, filename):
        """
        Returns structured classification dict. Falls back to filename-based label on error or low confidence.
        """
        fallback_label = classify_by_filename(filename)
        result = {
            "label": fallback_label,
            "confidence": 0.0,
            "alternatives": [],
            "raw_text": None,
            "used_fallback": True
        }

        if not openai or not self.api_key or not self.api_base:
            logging.warning("OpenAI not configured or package missing. Using filename fallback.")
            return result

        prompt = f"""
You are a document classifier. Read the document text and choose exactly one label from:
purchase_order, proforma_invoice, invoice, airway_bill, bill_of_entry_checklist, unknown.

Return ONLY a JSON object with keys:
  - label: one of the allowed labels
  - confidence: number between 0.0 and 1.0
  - alternatives: list of objects like {{ "label": <label>, "confidence": <0.0-1.0> }}

Document Text:
{document_text}

Return exactly JSON only.
"""
        try:
            resp = self.call_chat_completion(prompt, max_tokens=200, temperature=0.0)
            model_text = resp["text"]
            result["raw_text"] = model_text
            parsed = None
            try:
                parsed = json.loads(model_text)
            except Exception:
                start = model_text.find('{')
                end = model_text.rfind('}')
                if start != -1 and end != -1 and end > start:
                    try:
                        parsed = json.loads(model_text[start:end+1])
                    except Exception:
                        parsed = None
            if not parsed:
                logging.warning("Failed to parse classification JSON; using filename fallback")
                return result

            label = (parsed.get("label") or "").strip().lower()
            confidence = float(parsed.get("confidence", 0.0) or 0.0)
            alternatives = parsed.get("alternatives", [])

            valid_types = ['purchase_order', 'proforma_invoice', 'invoice', 'airway_bill', 'bill_of_entry_checklist', 'unknown']
            if label not in valid_types:
                logging.warning(f"OpenAI returned unexpected label '{label}'; falling back to filename")
                return result

            if confidence < self.classification_confidence_threshold:
                logging.info(f"Classification confidence {confidence} below threshold {self.classification_confidence_threshold}. Using filename fallback.")
                result.update({
                    "label": fallback_label,
                    "confidence": confidence,
                    "alternatives": alternatives,
                    "used_fallback": True
                })
                return result

            result.update({
                "label": label,
                "confidence": confidence,
                "alternatives": alternatives,
                "used_fallback": False
            })
            return result
        except Exception as e:
            logging.error(f"OpenAI classification failed: {e}")
            return result

    def test_connection(self):
        if not openai or not self.api_key or not self.api_base:
            raise Exception("OpenAI client not configured or package missing")
        self.call_chat_completion("Respond with 'connected'.", max_tokens=4, temperature=0.0)
        return True