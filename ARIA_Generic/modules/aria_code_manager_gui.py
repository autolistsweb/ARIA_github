"""
ARIA Code Manager GUI
=====================
Embeds into ARIA's Code tab (_build_code_tab).

Layout:
  LEFT  (280 px) — project file tree with line counts + dep badges
  RIGHT           — tabbed: Analysis | Modify | Output

Calls ARIACodeManager from aria_code_manager.py.
All outputs go to the ARIA folder\\code_manager_output\\ — source files never overwritten.
"""

import os
_ARIA_ROOT = (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))).lower() == "modules" else os.path.dirname(os.path.abspath(__file__)))  # the ARIA folder, found from this file
import threading
import tkinter as tk
import tkinter.ttk as ttk
import customtkinter as ctk
from tkinter import filedialog

try:
    from aria_code_manager import ARIACodeManager, ARIAModelRouter, FileAnalyser, CodeAnalyzer
    ENGINE_OK = True
except ImportError as _e:
    ENGINE_OK = False
    _ENGINE_ERR = str(_e)

BG_MAIN=("#F5F4EF"); BG_CARD=("#FFFFFF"); BG_HEADER=("#EDECE6")
BG_INPUT=("#FFFFFF"); BG_CODE=("#1e1b18"); BORDER=("#E3E1D9")
TEXT_HI=("#1A1815"); TEXT=("#4A4742"); TEXT_DIM=("#6B6862")
CYAN=("#C96442"); GREEN=("#3C8C5A"); AMBER=("#B8842A")
ERR=("#C0392B"); PURPLE=("#8A6FA8")
FONT_MONO=("Consolas",11); FONT_SM=("Consolas",9)


class CodeManagerPanel(ctk.CTkFrame):
    """Drop-in panel for ARIA's Code tab."""

    def __init__(self, master, app=None, **kwargs):
        super().__init__(master, fg_color=BG_MAIN, corner_radius=0, **kwargs)
        self.app=app
        self.grid_rowconfigure(0,weight=1)
        self.grid_columnconfigure(1,weight=1)
        self.manager=ARIACodeManager() if ENGINE_OK else None
        self._selected_files: list[str]=[]
        self._running=False
        self._output_content=""
        self._output_path=""
        self._build_left()
        self._build_right()
        if not ENGINE_OK:
            self._status(f"Engine not found: {_ENGINE_ERR}",ERR)

    # ══════════════════════════════════════════════════════════════════════════
    # LEFT — file tree
    # ══════════════════════════════════════════════════════════════════════════
    def _build_left(self):
        lf=ctk.CTkFrame(self,fg_color=BG_HEADER,corner_radius=0,width=282)
        lf.grid(row=0,column=0,sticky="nsew"); lf.grid_propagate(False)
        lf.grid_rowconfigure(1,weight=1); lf.grid_columnconfigure(0,weight=1)

        tb=ctk.CTkFrame(lf,fg_color=BG_HEADER,corner_radius=0,height=44)
        tb.grid(row=0,column=0,sticky="ew"); tb.grid_propagate(False)
        ctk.CTkLabel(tb,text="  📁 PROJECT",font=ctk.CTkFont("Consolas",10,"bold"),
            text_color=CYAN).pack(side="left",padx=8)
        ctk.CTkButton(tb,text="⟳",width=28,height=28,font=ctk.CTkFont("Consolas",13),
            fg_color="transparent",text_color=TEXT_DIM,hover_color=BORDER,corner_radius=4,
            command=self._scan_project).pack(side="right",padx=4)
        ctk.CTkButton(tb,text="＋",width=28,height=28,font=ctk.CTkFont("Consolas",13),
            fg_color="transparent",text_color=TEXT_DIM,hover_color=BORDER,corner_radius=4,
            command=self._open_file).pack(side="right",padx=2)

        tf=ctk.CTkFrame(lf,fg_color=BG_MAIN,corner_radius=0)
        tf.grid(row=1,column=0,sticky="nsew")
        tf.grid_rowconfigure(0,weight=1); tf.grid_columnconfigure(0,weight=1)

        sty=ttk.Style()
        sty.configure("ARIA.Treeview",background=BG_MAIN,foreground=TEXT,
            fieldbackground=BG_MAIN,rowheight=22,font=FONT_SM)
        sty.configure("ARIA.Treeview.Heading",background=BG_HEADER,
            foreground=TEXT_DIM,font=FONT_SM)
        sty.map("ARIA.Treeview",background=[("selected",BORDER)],
            foreground=[("selected",CYAN)])

        self.file_tree=ttk.Treeview(tf,style="ARIA.Treeview",
            columns=("lines",),show="tree headings",selectmode="extended")
        self.file_tree.heading("#0",text="File",anchor="w")
        self.file_tree.heading("lines",text="Lines",anchor="e")
        self.file_tree.column("#0",width=200,stretch=True)
        self.file_tree.column("lines",width=52,stretch=False,anchor="e")
        vsb=ctk.CTkScrollbar(tf,command=self.file_tree.yview,width=8)
        self.file_tree.configure(yscrollcommand=vsb.set)
        self.file_tree.grid(row=0,column=0,sticky="nsew")
        vsb.grid(row=0,column=1,sticky="ns")
        self.file_tree.bind("<<TreeviewSelect>>",self._on_tree_select)
        self.file_tree.bind("<Double-1>",self._on_tree_dbl)

    # ══════════════════════════════════════════════════════════════════════════
    # RIGHT — tabbed
    # ══════════════════════════════════════════════════════════════════════════
    def _build_right(self):
        rf=ctk.CTkFrame(self,fg_color=BG_MAIN,corner_radius=0)
        rf.grid(row=0,column=1,sticky="nsew")
        rf.grid_rowconfigure(1,weight=1); rf.grid_columnconfigure(0,weight=1)

        self._sv=tk.StringVar(value="  Ready — scan project or open a file")
        self._sl=ctk.CTkLabel(rf,textvariable=self._sv,
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM,anchor="w")
        self._sl.grid(row=0,column=0,sticky="ew",padx=12,pady=(6,2))

        self.sub=ctk.CTkTabview(rf,fg_color=BG_MAIN,
            segmented_button_fg_color=BG_HEADER,
            segmented_button_selected_color=BORDER,
            segmented_button_selected_hover_color="#E3E1D9",
            segmented_button_unselected_color=BG_HEADER,
            segmented_button_unselected_hover_color=BORDER,
            text_color=TEXT,text_color_disabled=TEXT_DIM,corner_radius=0)
        self.sub.grid(row=1,column=0,sticky="nsew")
        for t in ("  Analysis  ","  Modify  ","  Output  "):
            self.sub.add(t)
        self._build_analysis_tab(self.sub.tab("  Analysis  "))
        self._build_modify_tab(self.sub.tab("  Modify  "))
        self._build_output_tab(self.sub.tab("  Output  "))

    def _build_analysis_tab(self,p):
        p.grid_rowconfigure(0,weight=1); p.grid_columnconfigure(0,weight=1)
        self.atxt=tk.Text(p,bg=BG_CODE,fg=TEXT,font=FONT_MONO,wrap=tk.NONE,
            state=tk.DISABLED,relief=tk.FLAT,padx=20,pady=16,
            selectbackground=BORDER,highlightthickness=0,borderwidth=0)
        vsb=ctk.CTkScrollbar(p,command=self.atxt.yview,width=8)
        xsb=ctk.CTkScrollbar(p,command=self.atxt.xview,orientation="horizontal",height=8)
        self.atxt.configure(yscrollcommand=vsb.set,xscrollcommand=xsb.set)
        self.atxt.grid(row=0,column=0,sticky="nsew")
        vsb.grid(row=0,column=1,sticky="ns"); xsb.grid(row=1,column=0,sticky="ew")
        self.atxt.tag_configure("h1",foreground=CYAN,font=("Consolas",12,"bold"))
        self.atxt.tag_configure("h2",foreground=AMBER,font=("Consolas",10,"bold"))
        self.atxt.tag_configure("ok",foreground=GREEN)
        self.atxt.tag_configure("err",foreground=ERR)
        self.atxt.tag_configure("dim",foreground=TEXT_DIM)

    def _build_modify_tab(self,p):
        p.grid_rowconfigure(2,weight=1); p.grid_columnconfigure(0,weight=1)
        ctk.CTkLabel(p,text="  Instruction (natural language):",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM
        ).grid(row=0,column=0,sticky="w",padx=16,pady=(12,2))
        self.ibox=ctk.CTkTextbox(p,font=ctk.CTkFont("Consolas",11),
            fg_color=BG_INPUT,text_color=TEXT_HI,border_color=BORDER,
            border_width=1,corner_radius=4,height=80)
        self.ibox.grid(row=1,column=0,sticky="ew",padx=16,pady=(0,6))
        ctrl=ctk.CTkFrame(p,fg_color="transparent")
        ctrl.grid(row=3,column=0,sticky="ew",padx=16,pady=(0,6))
        model_name=self.manager.router.for_code() if self.manager else "unavailable"
        self._ml=ctk.CTkLabel(ctrl,text=f"  Model: {model_name}",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM)
        self._ml.pack(side="left")
        ctk.CTkButton(ctrl,text="⏹ Cancel",width=76,height=30,
            font=ctk.CTkFont("Consolas",9),fg_color="#F5E2DF",text_color=ERR,
            hover_color="#EFD2CE",corner_radius=4,
            command=self._cancel_mod).pack(side="right")
        ctk.CTkButton(ctrl,text="▶  Run",width=90,height=30,
            font=ctk.CTkFont("Consolas",10),fg_color="#E4EFE7",text_color=GREEN,
            hover_color="#D6E8DB",corner_radius=4,
            command=self._run_mod).pack(side="right",padx=(0,6))
        self.ptxt=tk.Text(p,bg=BG_CODE,fg=TEXT,font=("Consolas",10),wrap=tk.WORD,
            state=tk.DISABLED,relief=tk.FLAT,padx=16,pady=10,
            selectbackground=BORDER,highlightthickness=0,borderwidth=0)
        vsb=ctk.CTkScrollbar(p,command=self.ptxt.yview,width=8)
        self.ptxt.configure(yscrollcommand=vsb.set)
        self.ptxt.grid(row=2,column=0,sticky="nsew"); vsb.grid(row=2,column=1,sticky="ns")
        for t,c in (("ok",GREEN),("err",ERR),("dim",TEXT_DIM),("tok",PURPLE),("hi",CYAN)):
            self.ptxt.tag_configure(t,foreground=c)

    def _build_output_tab(self,p):
        p.grid_rowconfigure(1,weight=1); p.grid_columnconfigure(0,weight=1)
        tb=ctk.CTkFrame(p,fg_color=BG_HEADER,corner_radius=0,height=40)
        tb.grid(row=0,column=0,columnspan=2,sticky="ew"); tb.grid_propagate(False)
        self._ol=ctk.CTkLabel(tb,text="  No output yet",
            font=ctk.CTkFont("Consolas",9),text_color=TEXT_DIM)
        self._ol.pack(side="left",padx=12)
        ctk.CTkButton(tb,text="📂 Open folder",width=104,height=28,
            font=ctk.CTkFont("Consolas",9),fg_color=BORDER,text_color=AMBER,
            hover_color="#EAE8E0",corner_radius=4,
            command=lambda:os.startfile(
                self.manager.get_output_dir() if self.manager
                else os.path.join(_ARIA_ROOT, 'code_manager_output'))
        ).pack(side="right",padx=4,pady=6)
        ctk.CTkButton(tb,text="⬇ Save As…",width=96,height=28,
            font=ctk.CTkFont("Consolas",9),fg_color=BORDER,text_color=CYAN,
            hover_color="#EAE8E0",corner_radius=4,command=self._save_as
        ).pack(side="right",padx=(0,4),pady=6)
        ctk.CTkButton(tb,text="⎘ Copy",width=68,height=28,
            font=ctk.CTkFont("Consolas",9),fg_color=BORDER,text_color=TEXT,
            hover_color="#EAE8E0",corner_radius=4,command=self._copy
        ).pack(side="right",padx=(0,4),pady=6)
        self.otxt=tk.Text(p,bg=BG_CODE,fg=TEXT,font=FONT_MONO,wrap=tk.NONE,
            state=tk.DISABLED,relief=tk.FLAT,padx=20,pady=16,
            selectbackground=BORDER,highlightthickness=0,borderwidth=0)
        vsb=ctk.CTkScrollbar(p,command=self.otxt.yview,width=8)
        xsb=ctk.CTkScrollbar(p,command=self.otxt.xview,orientation="horizontal",height=8)
        self.otxt.configure(yscrollcommand=vsb.set,xscrollcommand=xsb.set)
        self.otxt.grid(row=1,column=0,sticky="nsew")
        vsb.grid(row=1,column=1,sticky="ns"); xsb.grid(row=2,column=0,sticky="ew")

    # ══════════════════════════════════════════════════════════════════════════
    # ACTIONS
    # ══════════════════════════════════════════════════════════════════════════
    def _scan_project(self):
        if not self.manager: return
        self._status("Scanning…",CYAN)
        def _do():
            def _prog(pct,fp):
                self._status(f"Scanning {int(pct*100)}%  {os.path.basename(fp)}",TEXT_DIM)
            graph=self.manager.scan_codebase(progress_cb=_prog)
            self.file_tree.delete(*self.file_tree.get_children())
            by_dir: dict[str,list]={}
            for fp,info in graph.items():
                by_dir.setdefault(os.path.dirname(fp),[]).append((fp,info))
            dir_nodes: dict[str,str]={}
            for d in sorted(by_dir):
                rel=os.path.relpath(d,self.manager.project_dir)
                n=self.file_tree.insert("","end",text=f"📁 {rel}",open=True,values=("",))
                dir_nodes[d]=n
            for d,files in sorted(by_dir.items()):
                pn=dir_nodes.get(d,"")
                for fp,info in sorted(files,key=lambda x:os.path.basename(x[0])):
                    lc=info["analysis"].get("line_count",0)
                    iby=len(info.get("imports_by",[]))
                    tag=f" ←{iby}" if iby else ""
                    self.file_tree.insert(pn,"end",
                        text=f"  {os.path.basename(fp)}{tag}",
                        values=(f"{lc:,}",),tags=("file",),iid=fp)
            self._show_analysis(self.manager.generate_report())
            self._status(f"Scanned {len(graph)} files",GREEN)
        threading.Thread(target=_do,daemon=True).start()

    def _open_file(self):
        path=filedialog.askopenfilename(
            initialdir=self.manager.project_dir if self.manager else _ARIA_ROOT,
            filetypes=[("Python","*.py"),("All","*.*")])
        if not path: return
        try:
            lc=len(open(path,"r",encoding="utf-8",errors="replace").readlines())
        except Exception: lc=0
        if path not in self.file_tree.get_children(""):
            self.file_tree.insert("","end",text=os.path.basename(path),
                values=(f"{lc:,}",),iid=path,tags=("file",))
        self.file_tree.selection_set(path)
        self._do_analysis(path)

    def _on_tree_select(self,_=None):
        self._selected_files=[s for s in self.file_tree.selection() if os.path.isfile(s)]

    def _on_tree_dbl(self,_=None):
        for s in self.file_tree.selection():
            if os.path.isfile(s): self._do_analysis(s); break

    def _do_analysis(self,fp):
        if not self.manager: return
        self._status(f"Analysing {os.path.basename(fp)}…",TEXT_DIM)
        def _do():
            a=self.manager.analyze_file(fp)
            out=[f"FILE: {fp}",
                 f"Lines: {a.get('line_count',0):,}    SHA: {a.get('sha256','')}","",
                 "── IMPORTS ──────────────────────────────────────────────────────"]
            for imp in sorted(a.get("imports",[])):
                out.append(f"  import {imp}")
            if a.get("imports_by"):
                out+=["","── IMPORTED BY ──────────────────────────────────────────────"]
                for iby in sorted(a.get("imports_by",[])):
                    out.append(f"  ← {os.path.relpath(iby,self.manager.project_dir)}")
            out+=["","── STRUCTURE ────────────────────────────────────────────────────"]
            for sec in a.get("sections",[]):
                ind="    " if sec.kind=="method" else "  "
                out.append(f"{ind}{'class' if sec.kind=='class' else 'def':5s}  "
                           f"{sec.name:<40} L{sec.start:>5}–{sec.end}")
            if a.get("error"):
                out.append(f"\n⚠ Parse error: {a['error']}")
            self._show_analysis("\n".join(out))
            self._status(f"Analysis done — {a.get('line_count',0):,} lines",GREEN)
        threading.Thread(target=_do,daemon=True).start()

    def _run_mod(self):
        if not self.manager or self._running: return
        instr=self.ibox.get("1.0",tk.END).strip()
        if not instr: self._status("⚠ Enter an instruction",AMBER); return
        targets=self._selected_files or []
        if not targets: self._status("⚠ Select files in tree first",AMBER); return
        self._running=True
        self._pclear()
        self._pw(f"Modifying {len(targets)} file(s)\nInstruction: {instr}\n"
                 f"Model: {self.manager.router.for_code()}\n{'─'*60}\n","hi")
        def _do():
            try:
                for evt in self.manager.request_modification(
                        instr, targets,
                        token_cb=lambda tok: self._pw(tok,"tok")):
                    s=evt.get("status",""); fp=evt.get("file","")
                    name=os.path.basename(fp) if fp else ""
                    if s=="start":
                        self._pw(f"\n● {name}  ({evt.get('chunks',1)} chunk(s))\n","hi")
                    elif s=="chunk":
                        self._pw(f"\n  {evt['tokens']}\n","dim")
                    elif s=="done":
                        out=evt.get("output_path","")
                        self._load_output(out)
                        self._pw(f"\n✅ {name} → {out}  ({evt.get('lines',0):,} lines)\n","ok")
                    elif s=="error":
                        self._pw(f"\n❌ {name}: {evt.get('error','')}\n","err")
                    elif s=="complete":
                        n=len(evt.get("files_modified",[]))
                        self._pw(f"\n{'─'*60}\nDone — {n} file(s) in code_manager_output\\\n","ok")
                        self._status(f"Complete — {n} file(s) modified",GREEN)
            finally:
                self._running=False
        threading.Thread(target=_do,daemon=True).start()

    def _cancel_mod(self):
        if self.manager: self.manager.client.cancel()
        self._running=False; self._status("Cancelled",AMBER)

    # ── output helpers ────────────────────────────────────────────────────────
    def _load_output(self,path):
        try:
            with open(path,"r",encoding="utf-8",errors="replace") as f:
                content=f.read()
            self._output_content=content; self._output_path=path
            lc=len(content.splitlines())
            self.otxt.configure(state=tk.NORMAL)
            self.otxt.delete("1.0",tk.END); self.otxt.insert(tk.END,content)
            self.otxt.configure(state=tk.DISABLED)
            self._ol.configure(text=f"  {os.path.basename(path)}  ·  {lc:,} lines",
                text_color=GREEN)
            self.sub.set("  Output  ")
        except Exception as e:
            self._ol.configure(text=f"  Error: {e}",text_color=ERR)

    def show_code(self,code,label=""):
        """Called by ARIADesktop when it generates code in chat."""
        self._output_content=code
        lc=len(code.splitlines())
        self.otxt.configure(state=tk.NORMAL)
        self.otxt.delete("1.0",tk.END); self.otxt.insert(tk.END,code)
        self.otxt.configure(state=tk.DISABLED)
        self._ol.configure(text=f"  {label or 'Generated'}  ·  {lc:,} lines",text_color=CYAN)

    def _save_as(self):
        if not self._output_content: return
        path=filedialog.asksaveasfilename(
            initialdir=self.manager.get_output_dir() if self.manager
                        else os.path.join(_ARIA_ROOT, 'code_manager_output'),
            defaultextension=".py",filetypes=[("Python","*.py"),("All","*.*")])
        if path:
            with open(path,"w",encoding="utf-8") as f: f.write(self._output_content)
            self._ol.configure(text=f"  Saved → {path}",text_color=GREEN)

    def _copy(self):
        if self._output_content:
            self.clipboard_clear(); self.clipboard_append(self._output_content)
            self._ol.configure(text="  ✓ Copied",text_color=GREEN)

    # ── text widget helpers ───────────────────────────────────────────────────
    def _show_analysis(self,text):
        self.atxt.configure(state=tk.NORMAL); self.atxt.delete("1.0",tk.END)
        for line in text.splitlines():
            tag="dim"
            if line.startswith("FILE:") or line.startswith("##"): tag="h1"
            elif line.startswith("──"): tag="h2"
            elif line.startswith("  import") or line.startswith("  class") \
                 or line.startswith("  def"): tag="ok"
            elif line.startswith("  ←"): tag="err"
            self.atxt.insert(tk.END,line+"\n",tag)
        self.atxt.configure(state=tk.DISABLED)

    def _pw(self,text,tag=""):
        def _do():
            self.ptxt.configure(state=tk.NORMAL)
            self.ptxt.insert(tk.END,text,tag)
            self.ptxt.see(tk.END)
            self.ptxt.configure(state=tk.DISABLED)
        try: self.after(0,_do)
        except Exception: pass

    def _pclear(self):
        self.ptxt.configure(state=tk.NORMAL)
        self.ptxt.delete("1.0",tk.END)
        self.ptxt.configure(state=tk.DISABLED)

    def _status(self,msg,colour=TEXT_DIM):
        def _do():
            self._sv.set(f"  {msg}"); self._sl.configure(text_color=colour)
        try: self.after(0,_do)
        except Exception: pass
