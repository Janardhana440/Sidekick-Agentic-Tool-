import os
import base64
from email import encoders
from typing import List, Optional, Any
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, PrivateAttr
from email.mime.base import MIMEBase
from email.mime.text import MIMEText
from googleapiclient.discovery import build
from email.mime.multipart import MIMEMultipart
from langchain.tools import tool
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow

load_dotenv(override=True)

def create_service():
    CLIENT_SECRET_FILE = os.getenv("GMAIL_CLIENT_SECRET_FILE")
    API_SERVICE_NAME = os.getenv("GMAIL_API_NAME", "gmail")
    API_VERSION = os.getenv("GMAIL_API_VERSION", "v1")
    SCOPES = os.getenv("GMAIL_SCOPES", "").split(",")

    creds = None
    token_dir = 'token_files'
    token_file = f'token_{API_SERVICE_NAME}_{API_VERSION}.json'
    token_path = os.path.join(os.getcwd(), token_dir, token_file)

    os.makedirs(os.path.dirname(token_path), exist_ok=True)

    if os.path.exists(token_path):
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        
        with open(token_path, 'w') as token:
            token.write(creds.to_json())
    
    return build(API_SERVICE_NAME, API_VERSION, credentials=creds, static_discovery=False)

class GmailAPIWrapper(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    
    # PrivateAttr tells Pydantic to completely ignore this for validation
    _service: Any = PrivateAttr()

    def __init__(self, **data):
        super().__init__(**data)
        self._service = create_service()

    def get_tools(self) -> list:
        """
        Tools are defined locally inside this method to prevent Pydantic 
        from trying to validate them as class fields.
        """
        
        @tool
        def get_email_messages(folder_name: str = 'INBOX', max_results: int = 5) -> list:
            """Retrieve email messages from user's mailbox. folder_name is usually 'INBOX'."""
            labels = self._service.users().labels().list(userId='me').execute().get('labels', [])
            folder_label_id = next((l['id'] for l in labels if l['name'].lower() == folder_name.lower()), 'INBOX')
            
            results = self._service.users().messages().list(
                userId='me', labelIds=[folder_label_id], maxResults=max_results
            ).execute()
            
            return results.get('messages', [])

        @tool
        def send_email(to: str, subject: str, body: str, body_type: str = 'plain', attachment_paths: List[str] = None) -> dict:
            """Send an email using Gmail API. body_type is 'plain' or 'html'."""
            message = MIMEMultipart()
            message['to'] = to
            message['subject'] = subject
            message.attach(MIMEText(body, body_type))

            if attachment_paths:
                for pth in attachment_paths:
                    if os.path.exists(pth):
                        filename = os.path.basename(pth)
                        with open(pth, 'rb') as f:
                            part = MIMEBase("application", "octet-stream")
                            part.set_payload(f.read())
                        encoders.encode_base64(part)
                        part.add_header("Content-Disposition", f"attachment; filename={filename}")
                        message.attach(part)

            raw_msg = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')
            return self._service.users().messages().send(userId='me', body={'raw': raw_msg}).execute()

        return [get_email_messages, send_email]