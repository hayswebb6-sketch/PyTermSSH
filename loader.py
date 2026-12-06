import json
import pathlib
from tkinter import messagebox as msg
import keyring
import uuid
appdata=pathlib.Path.home() / "AppData" / "Roaming" / "PyTermSSH"
appdata.mkdir(parents=True,exist_ok=True)
file_path=appdata / "sessions_ID.json"
if not file_path.exists():
    file_path.write_text("{}")
class loader:
    def __init__(self,password=None,username=None,IP=None,hostname=None,path=None,ID=None):
        self.password=password
        self.username=username
        self.IP=IP
        self.ID=ID if ID is not None else str(uuid.uuid4())
        self.path=pathlib.Path(path) if path else file_path
        self.hostname=hostname
    def store(self):
        "Stores the data in the json file"
        try:
            pre_data=json.loads(self.path.read_text())
        except (FileNotFoundError ,json.decoder.JSONDecodeError):
            pre_data={}
        keyring.set_password("PyTermSSH", self.ID, self.password)
        pre_data[self.ID]={
            "hostname":self.hostname,
            "IP":self.IP,
            "username":self.username
        }
        self.path.write_text(json.dumps(pre_data,indent=4))
    def load(self):
        "Get stored user data if avilable."
        if not self.path.exists():
            msg.showerror("Error","No session found.")
            return None
        data=json.loads(self.path.read_text())
        if self.ID not in data:
            msg.showerror("Error","No session found.")
            return None
        session_data=data[self.ID]
        password=keyring.get_password("PyTermSSH", self.ID)
        if password is None:  
            msg.showerror("Error", "Session password not found.")
            return None
        return session_data,password
