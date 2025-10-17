import logging
import json
import re
import os
from datetime import datetime
from azure.storage.blob import BlobServiceClient

class BlobService:
    def __init__(self):
        self.connection_string = os.getenv("AzureWebJobsStorage")
        if not self.connection_string:
            raise ValueError("AzureWebJobsStorage connection string not found")

    def store_results_as_json(self, filename, document_type, extracted_data):
        try:
            blob_service_client = BlobServiceClient.from_connection_string(self.connection_string)
            container_name = "bgsw-data-extracted"
            try:
                blob_service_client.create_container(container_name)
                logging.info(f"Created container: {container_name}")
            except Exception as e:
                logging.debug(f"Container creation info: {str(e)}")

            result_data = {
                "filename": filename,
                "document_type": document_type,
                "processed_at": datetime.now().isoformat(),
                "extracted_data": extracted_data,
                "processing_method": "blob_trigger"
            }

            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            clean_filename = re.sub(r'[^\w\-_\.]', '_', filename)
            json_filename = f"{document_type}/{timestamp}_{clean_filename}_results.json"

            blob_client = blob_service_client.get_blob_client(container=container_name, blob=json_filename)
            blob_client.upload_blob(json.dumps(result_data, indent=2, default=str), overwrite=True)

            logging.info(f"Results stored: {json_filename}")
            return {"status": "success", "location": json_filename}
        except Exception as e:
            logging.error(f"Storage error: {str(e)}")
            return {"status": "error", "error": str(e)}

    def store_error_as_json(self, filename, error_data):
        try:
            blob_service_client = BlobServiceClient.from_connection_string(self.connection_string)
            container_name = "bgsw-processing-errors"
            try:
                blob_service_client.create_container(container_name)
                logging.info(f"Created error container: {container_name}")
            except Exception:
                pass

            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            clean_filename = re.sub(r'[^\w\-_\.]', '_', filename)
            error_filename = f"errors/{timestamp}_{clean_filename}_error.json"

            blob_client = blob_service_client.get_blob_client(container=container_name, blob=error_filename)
            blob_client.upload_blob(json.dumps(error_data, indent=2, default=str), overwrite=True)

            logging.info(f"Error stored: {error_filename}")
            return {"status": "success", "location": error_filename}
        except Exception as e:
            logging.error(f"Error storage failed: {str(e)}")
            return {"status": "error", "error": str(e)}

    def test_connection(self):
        try:
            blob_service_client = BlobServiceClient.from_connection_string(self.connection_string)
            list(blob_service_client.list_containers(max_results=1))
            logging.info("Blob storage connection test successful")
            return True
        except Exception as e:
            logging.error(f"Blob storage connection test failed: {str(e)}")
            raise