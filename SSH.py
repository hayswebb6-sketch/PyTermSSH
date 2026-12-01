import paramiko as para
ip_ssh=input('Enter the SSH server IP address: ')
username_ssh=input('Enter the SSH server username: ')
password_ssh=input('Enter the SSH server password: ')
print()
ssh=para.SSHClient()
ssh.set_missing_host_key_policy(para.AutoAddPolicy())
ssh.connect(ip_ssh,port=22,username=username_ssh,password=password_ssh)
stdinhost,stdouthost,stderrhost=ssh.exec_command('hostname')
hostname=stdouthost.read()

stdinu, stidoutu,sterru=ssh.exec_command('whoami')
username=stidoutu.read().decode().strip()
channel=ssh.invoke_shell()

while True:
    if channel.recv_ready()==True:
        print(channel.recv(1024).decode())
        user_input=input(f"{username}@{hostname.decode().strip()}:~$ ")
        if user_input=='exit':
            channel.close()
            break
        else:
            channel.send(user_input)

