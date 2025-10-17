import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import azure.functions as func
import logging
import json
from datetime import datetime


from services.document_processor import DocumentProcessor

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

@app.blob_trigger(arg_name="myblob", 
                 path="bgsw-invoice/{name}",
                 connection="AzureWebJobsStorage")
def bgsw_process_invoice(myblob: func.InputStream) -> None:
    try:
        blob_name = myblob.name.split('/')[-1]
        logging.info(f'Invoice processing triggered for file: {blob_name}')
        logging.info(f'File size: {myblob.length} bytes')
        processor = DocumentProcessor()
        result = processor.process_document_from_blob(blob_name, myblob.read())
        logging.info(f'Invoice processing completed: {json.dumps(result, default=str)}')
    except Exception as e:
        logging.error(f'Error in invoice processing: {str(e)}', exc_info=True)
        try:
            processor = DocumentProcessor()
            processor.store_error_result(myblob.name.split('/')[-1], str(e))
        except Exception:
            logging.error("Failed to store error result")

@app.route(route="health_check")
def health_check(req: func.HttpRequest) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps({
            "status": "healthy", 
            "timestamp": datetime.now().isoformat(),
            "service": "BGSW Invoice Processing System",
            "trigger_type": "blob_storage",
            "container": "bgsw-invoice"
        }),
        status_code=200,
        headers={"Content-Type": "application/json"}
    )

@app.route(route="test_services")
def test_services(req: func.HttpRequest) -> func.HttpResponse:
    try:
        processor = DocumentProcessor()
        test_results = processor.test_all_services()
        return func.HttpResponse(
            json.dumps(test_results),
            status_code=200,
            headers={"Content-Type": "application/json"}
        )
    except Exception as e:
        logging.error(f'Error in service test: {str(e)}')
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            status_code=500,
            headers={"Content-Type": "application/json"}
        )