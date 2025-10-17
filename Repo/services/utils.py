import logging

def classify_by_filename(filename):
    """Fallback classification based on filename"""
    filename_lower = filename.lower()
    if 'purchase' in filename_lower and 'order' in filename_lower:
        return 'purchase_order'
    elif 'proforma' in filename_lower:
        return 'proforma_invoice'
    elif 'invoice' in filename_lower:
        return 'invoice'
    elif 'airway' in filename_lower or 'waybill' in filename_lower:
        return 'airway_bill'
    elif 'bill' in filename_lower and 'entry' in filename_lower:
        return 'bill_of_entry_checklist'
    else:
        logging.info(f"Unknown document type for filename: {filename}")
        return 'unknown'