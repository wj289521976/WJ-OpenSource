"""弹出一个选择文件夹的原生窗口，把选中的路径打印出来。

被网页后台当作子进程调用：用户点"选择书库文件夹"，这里弹出 Windows 的
选文件夹对话框，选完把路径打印给后台。取消就什么都不打印。
"""

import tkinter as tk
from tkinter import filedialog

root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
path = filedialog.askdirectory(title="选择放小说 TXT 的文件夹")
if path:
    print(path)
