import paramiko as para
import tkinter as tk
import re
from tkinter import messagebox as msg
import threading
from mono import Terminal
import mono.terminal as mono_terminal
orginial_strip=mono_terminal.strip_ansi_escape_sequences
def strip_osc(text):
    text=re.sub(r"\x1b\].*?(?:\x07|\x1b\\)", "", text, flags=re.DOTALL)
    return orginial_strip(text)
mono_terminal.strip_ansi_escape_sequences = strip_osc
input_start="1.0"
recived=""
PROMPT_MARKER="__PYSSH_PROMPT__"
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
    except Exception as e:
        msg.showerror("Error", f"Error while connecting to SSH server: {e}")
        return
    stdinhost, stdouthost, stderrhost=ssh.exec_command('hostname')
    hostname=stdouthost.read().decode().strip()

    stdinu, stidoutu, stderru=ssh.exec_command('whoami')
    username=stidoutu.read().decode().strip()
    channel=ssh.invoke_shell(term="xterm-256color")
    ssh_console.p=SSH_adapter(channel)
    ssh_console.alive=True
    ssh_console.last_command=None
    threading.Thread(target=ssh_console._write_loop, daemon=True).start()
    return

root=tk.Tk()
ip_ssh_frame=tk.Frame(root)
ip_ssh_label=tk.Label(ip_ssh_frame, text='Enter the SSH server IP address: ')
ip_ssh=tk.Entry(ip_ssh_frame, width=30)
ip_ssh_frame.pack()
ip_ssh_label.pack(anchor='w')
ip_ssh.pack()

user_ssh_frame=tk.Frame(root)
user_ssh_label=tk.Label(user_ssh_frame, text='Enter the SSH server username: ')
username_ssh=tk.Entry(user_ssh_frame, width=30)
user_ssh_frame.pack()
user_ssh_label.pack(anchor='w')
username_ssh.pack()

password_ssh_frame=tk.Frame(root)
password_ssh_label=tk.Label(password_ssh_frame, text='Enter the SSH server password: ')
password_ssh=tk.Entry(password_ssh_frame,width=30, show='*')
password_ssh_frame.pack()
password_ssh_label.pack(anchor='w')
password_ssh.pack()

connect_button=tk.Button(root, text='Connect', command=ssh_connect)
connect_button.pack()

ssh_console=Terminal(root)
ssh_console.pack(fill="both", expand=True)

root.mainloop()