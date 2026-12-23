import os
import sys
import threading
import tkinter.filedialog as filedialog
from pathlib import Path
import customtkinter as ctk

# 导入你现有的核心提取函数
from extract import batch_process

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")


class RedirectText:
    """把 print() 输出重定向到界面日志框"""
    def __init__(self, textbox):
        self.textbox = textbox

    def write(self, text):
        if text:
            self.textbox.after(0, self._append, text)

    def _append(self, text):
        self.textbox.configure(state="normal")
        self.textbox.insert("end", text)
        self.textbox.see("end")
        self.textbox.configure(state="disabled")

    def flush(self):
        pass


class WenKeTextApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("WenKeText - 知网 PDF 批量提取与引文溯源工具")
        self.geometry("680x500")
        self.resizable(False, False)

        self.input_dir = ctk.StringVar(value=str(Path("papers").resolve()))
        self.output_dir = ctk.StringVar(value=str(Path("outputs").resolve()))

        self._build_ui()

    def _build_ui(self):
        # 标题
        title_label = ctk.CTkLabel(
            self, text="WenKeText｜文科拾引", font=ctk.CTkFont(size=22, weight="bold")
        )
        title_label.pack(pady=(20, 4))

        subtitle_label = ctk.CTkLabel(
            self,
            text="面向人文社科研究者的知网 PDF 批量提取、双页码溯源与 AI 阅读包生成工具",
            font=ctk.CTkFont(size=12),
            text_color="gray",
        )
        subtitle_label.pack(pady=(0, 18))

        # 路径选择区
        form_frame = ctk.CTkFrame(self)
        form_frame.pack(fill="x", padx=28, pady=6)

        ctk.CTkLabel(form_frame, text="文献文件夹：", width=90, anchor="w").grid(
            row=0, column=0, padx=(14, 4), pady=12
        )
        ctk.CTkEntry(form_frame, textvariable=self.input_dir, width=390).grid(
            row=0, column=1, padx=4, pady=12
        )
        ctk.CTkButton(
            form_frame, text="选择目录", width=90, command=self._choose_input
        ).grid(row=0, column=2, padx=(4, 14), pady=12)

        ctk.CTkLabel(form_frame, text="输出文件夹：", width=90, anchor="w").grid(
            row=1, column=0, padx=(14, 4), pady=(0, 12)
        )
        ctk.CTkEntry(form_frame, textvariable=self.output_dir, width=390).grid(
            row=1, column=1, padx=4, pady=(0, 12)
        )
        ctk.CTkButton(
            form_frame, text="选择目录", width=90, command=self._choose_output
        ).grid(row=1, column=2, padx=(4, 14), pady=(0, 12))

        # 操作按钮区
        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(fill="x", padx=28, pady=14)

        self.run_btn = ctk.CTkButton(
            btn_frame,
            text="一键生成 AI 阅读包",
            height=40,
            font=ctk.CTkFont(size=15, weight="bold"),
            command=self._start_task,
        )
        self.run_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.open_btn = ctk.CTkButton(
            btn_frame,
            text="打开输出目录",
            height=40,
            width=140,
            fg_color="gray40",
            hover_color="gray30",
            command=self._open_output,
        )
        self.open_btn.pack(side="right")

        # 日志输出区
        self.log_box = ctk.CTkTextbox(self, height=200, state="disabled")
        self.log_box.pack(fill="both", expand=True, padx=28, pady=(0, 20))
        self._log("就绪。请选择存放知网 PDF 的文件夹，然后点击「一键生成 AI 阅读包」。\n")

    def _choose_input(self):
        folder = filedialog.askdirectory(title="选择存放知网 PDF 的文件夹")
        if folder:
            self.input_dir.set(folder)

    def _choose_output(self):
        folder = filedialog.askdirectory(title="选择 AI 阅读包输出位置")
        if folder:
            self.output_dir.set(folder)

    def _open_output(self):
        out_path = Path(self.output_dir.get())
        out_path.mkdir(parents=True, exist_ok=True)
        os.startfile(out_path)

    def _log(self, msg: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _start_task(self):
        in_dir = self.input_dir.get().strip()
        out_dir = self.output_dir.get().strip()
        if not in_dir or not Path(in_dir).exists():
            self._log("[错误] 输入文件夹不存在，请重新选择。\n")
            return

        self.run_btn.configure(state="disabled", text="正在提取中...")
        self._log(f"\n--- 开始批量处理 ---\n输入: {in_dir}\n输出: {out_dir}\n")

        def worker():
            old_stdout = sys.stdout
            sys.stdout = RedirectText(self.log_box)
            try:
                batch_process(input_dir=in_dir, output_dir=out_dir)
            except Exception as e:
                print(f"[运行异常] {e}")
            finally:
                sys.stdout = old_stdout
                self.after(
                    0,
                    lambda: self.run_btn.configure(
                        state="normal", text="一键生成 AI 阅读包"
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    app = WenKeTextApp()
    app.mainloop()