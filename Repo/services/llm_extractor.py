import os
import json
import logging
from .openai_service import OpenAIService

class LLMExtractor:
    def __init__(self):
        self.openai = OpenAIService()
        try:
            self.field_conf_threshold = float(os.getenv("LLM_FIELD_CONFIDENCE_THRESHOLD", "0.6"))
        except Exception:
            self.field_conf_threshold = 0.6
        try:
            self.max_ctx_chars = int(os.getenv("LLM_CONTEXT_CHARS", "3000"))
        except Exception:
            self.max_ctx_chars = 3000

    def build_context(self, fr_extraction):
        parts = []
        if fr_extraction.get("content"):
            parts.append("Document content (truncated):")
            parts.append(fr_extraction["content"][: self.max_ctx_chars])

        kv = fr_extraction.get("fields") or {}
        if kv:
            parts.append("\nDetected key-value candidates:")
            for k, v in list(kv.items())[:50]:
                parts.append(f"{k} : {v}")

        tables = fr_extraction.get("tables") or []
        if tables:
            try:
                first_table = tables[0]
                rows = {}
                for c in first_table.get("cells", [])[:400]:
                    r = c.get("row_index", 0)
                    rows.setdefault(r, []).append(c.get("content",""))
                parts.append("\nFirst table snippet:")
                for r in sorted(rows.keys())[:12]:
                    parts.append(" | ".join(rows[r]))
            except Exception:
                parts.append("\nTable snippet (raw):")
                parts.append(str(first_table))

        lines = fr_extraction.get("lines") or []
        if lines:
            parts.append("\nTop lines:")
            parts.extend(lines[:80])

        ctx = "\n".join(parts)
        if len(ctx) > self.max_ctx_chars:
            ctx = ctx[: self.max_ctx_chars]
        return ctx

    def extract_fields_with_llm(self, fr_extraction, filename, target_fields):
        """
        Returns dict: field -> {value, confidence, source='llm'}
        target_fields: list of canonical field keys (strings).
        """
        ctx = self.build_context(fr_extraction)
        fields_csv = ", ".join(target_fields)
        prompt = f"""
You are an extraction assistant. Given the OCR/form-recognizer context, extract these fields: {fields_csv}.

Context (truncated):
{ctx}

Return EXACTLY JSON only. The JSON must have keys for each target field. Each value must be an object:
  - value: string (or null if not present)
  - confidence: number between 0.0 and 1.0

Example:
{{ "supplier_name": {{ "value":"ACME Ltd", "confidence":0.92 }}, "supplier_address": {{ "value":"1 Main St", "confidence":0.88 }} }}

Return JSON ONLY.
"""
        try:
            resp = self.openai.call_chat_completion(prompt, max_tokens=700, temperature=0.0)
            model_text = resp.get("text", "") or ""
            parsed = None
            try:
                parsed = json.loads(model_text)
            except Exception:
                s = model_text.find('{'); e = model_text.rfind('}')
                if s != -1 and e != -1 and e > s:
                    try:
                        parsed = json.loads(model_text[s:e+1])
                    except Exception as ex:
                        logging.warning(f"Failed to parse LLM output JSON: {ex}")
                        parsed = None

            out = {}
            for f in target_fields:
                raw = parsed.get(f) if isinstance(parsed, dict) else None
                if isinstance(raw, dict):
                    try:
                        conf = float(raw.get("confidence") or 0.0)
                    except Exception:
                        conf = 0.0
                    out[f] = {"value": raw.get("value"), "confidence": conf, "source": "llm"}
                elif isinstance(raw, str):
                    out[f] = {"value": raw, "confidence": 0.8, "source": "llm"}
                else:
                    out[f] = {"value": None, "confidence": 0.0, "source": "llm"}
            return out
        except Exception as e:
            logging.error(f"LLM extraction failed: {e}")
            return {f: {"value": None, "confidence": 0.0, "source": "llm"} for f in target_fields}