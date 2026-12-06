import paramiko as para
import tkinter as tk
import re
from tkinter import messagebox as msg
import threading
from mono import Terminal
import json
import pathlib
import mono.terminal as mono_terminal
from loader import loader

orginial_strip=mono_terminal.strip_ansi_escape_sequences
def strip_osc(text):
    text=re.sub(r"\x1b\].*?(?:\x07|\x1b\\)", "", text, flags=re.DOTALL)
    return orginial_strip(text)
mono_terminal.strip_ansi_escape_sequences = strip_osc
input_start="1.0"
recived=""
PROMPT_MARKER="__PYSSH_PROMPT__"
file=pathlib.Path("sessions_ID.json")
if not file.exists() or file.stat().st_size==0:
    file.write_text("{}")
class SSH_adapter:

    def __init__(self, channel):
        self.channel = channel

    def read(self):
        try:
            data=self.channel.recv(4096)
            return data.decode("utf-8", errors="replace")
        except(EOFError,OSError):
            return ""
    def write(self, data):
        self.channel.sendall(data.encode("utf-8"))

    def sendintr(self):
        self.channel.send("\x03")

    def close(self):
        self.channel.close()

    def setwinsize(self,rows,columns):
        self.channel.resize_pty(width=columns,height=rows)
        
def ssh_connect():
    global input_start
    global ssh
    global channel
    global username
    global hostname
    ip=ip_ssh.get()
    username=username_ssh.get()
    password=password_ssh.get()

    ssh=para.SSHClient()
    ssh.set_missing_host_key_policy(para.AutoAddPolicy())
    try:
        ssh.connect(ip,port=22,username=username,password=password)
        stdinu, stidoutu, stderru=ssh.exec_command('whoami')
        ssh_username=stidoutu.read().decode().strip()
        stdinhost, stdouthost, stderrhost=ssh.exec_command('hostname')
        hostname=stdouthost.read().decode().strip()
    except Exception as e:
        msg.showerror("Error", f"Error while connecting to SSH server: {e}")
        return
    stdinhost, stdouthost, stderrhost=ssh.exec_command('hostname')
    hostname=stdouthost.read().decode().strip()

    channel=ssh.invoke_shell(term="xterm-256color")
    ssh_console.p=SSH_adapter(channel)
    ssh_console.alive=True
    ssh_console.last_command=None
    threading.Thread(target=ssh_console._write_loop, daemon=True).start()
    saved_session=loader(password=password, username=ssh_username, IP=ip, hostname=hostname)
    saved_session.store()
    refresh_session()
    terminal_frame.tkraise()
    return
def refresh_session():
    session_lb.delete(0, tk.END)
    data=json.loads(file.read_text())
    global session_ids
    session_ids=list(data.keys())
    for ID in session_ids:
        session_lb.insert(tk.END, data[ID]["hostname"])
def load_session():
    data=json.loads(file.read_text())
    session_ids=list(data.keys())
    for ID in session_ids:
        session_lb.insert(tk.END, data[ID]["hostname"])
    session=[password_ssh.get(),username_ssh.get(),ip_ssh.get(),hostname,None]
    selected_index=session_lb.curselection()
    if not selected_index:
        msg.showerror("Error", "No session selected")
        return
    selected_id=session_ids[selected_index[0]]


root=tk.Tk()
screen_width=root.winfo_screenwidth()
screen_height=root.winfo_screenheight()
root.geometry(f"{screen_width}x{screen_height}")
root.config(bg="black")

sidebar=tk.Frame(root,bg="#111111",width=200,highlightbackground="white",highlightthickness=1)
sidebar.pack(side="left",fill="y")
sidebar.pack_propagate(False)

main_frame=tk.Frame(root,bg="black")
main_frame.pack(side='right',fill="both", expand=True)

connect_frame=tk.Frame(main_frame,bg="black")
connect_frame.place(relwidth=1,relheight=1)

terminal_frame=tk.Frame(main_frame, bg="black")
terminal_frame.place(relwidth=1,relheight=1)

session_frame=tk.Frame(main_frame,bg="black")
session_frame.place(relwidth=1,relheight=1)

connect_frame.tkraise()

connect_btn=tk.Button(sidebar,text="Connect",fg="white",bg="#111111",command=connect_frame.tkraise,highlightbackground="white",highlightthickness=1)
connect_btn.grid(sticky="ew",pady=5,row=0, column=0)

terminal_btn=tk.Button(sidebar,text="Terminal",fg="white",bg="#111111",command=terminal_frame.tkraise,highlightbackground="white",highlightthickness=1)
terminal_btn.grid(sticky="ew",pady=5,row=1,column=0)

session_btn=tk.Button(sidebar,text="Sessions",fg="white",bg="#111111",command=lambda:(refresh_session(),session_frame.tkraise),highlightbackground="white",highlightthickness=1)
session_btn.grid(sticky="ew",pady=5,row=2,column=0)

ip_ssh_label=tk.Label(connect_frame, text='Enter the SSH server IP address: ', fg="white", bg="black").grid(row=1,column=1)
ip_ssh=tk.Entry(connect_frame, width=30, fg="white", bg="black")
ip_ssh.grid(row=1,column=2)

user_ssh_label=tk.Label(connect_frame, text='Enter the SSH server username: ', fg="white", bg="black").grid(row=2,column=1)
username_ssh=tk.Entry(connect_frame, width=30, fg="white", bg="black")
username_ssh.grid(row=2,column=2)


password_ssh_label=tk.Label(connect_frame, text='Enter the SSH server password: ', fg="white", bg="black").grid(row=3,column=1)
password_ssh=tk.Entry(connect_frame,width=30, show='*', fg="white", bg="black")
password_ssh.grid(row=3,column=2)


connect_button=tk.Button(connect_frame, text='Connect', fg="white", bg="black", font=("Cascadia Code", 30, "bold"),command=ssh_connect)
connect_button.grid(row=2, column=4, columnspan=3, sticky="ew", pady=2, padx=2)

ssh_console=Terminal(terminal_frame)
ssh_console.pack(fill="both", expand=True)

session_lb=tk.Listbox(session_frame, width=30, height=10, fg="white", bg="black")
session_lb_load=tk.Button(session_frame, text='Load', fg="white", bg="black", font=("Cascadia Code", 30, "bold"),command=load_session)
session_lb.pack(pady=10)
session_lb_load.pack(pady=10)

root.mainloop()
