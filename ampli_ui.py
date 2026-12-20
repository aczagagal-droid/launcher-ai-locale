"""Grafica «amplificatore» del launcher: testata con strumenti a profilo ribassato, spia, manopola e tema scuro.

Usa tkinter e Pillow (già installato con gradio). I colori sono quelli di Amplificatore Virtuale:
grafite per le superfici, ambra per ciò che è acceso, rosso solo per fermare e saturare.
"""
import math
import sys
import time
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

COL = {
    "sfondo": "#1d1c20", "carta": "#28272c", "testata": "#17161a", "testata2": "#b3b0b5",
    "accento": "#f2a93b", "accento_scuro": "#ffc266", "rosso": "#c93a2a", "rosso_scuro": "#e0503f",
    "verde": "#6fd08c", "testo": "#f0eeea", "grigio": "#aba8ad", "bordo": "#4f4e56", "arancio": "#ffb65c",
    "pozzo": "#131216", "controllo": "#3c3b42", "controllo_su": "#4f4e57", "su_ambra": "#231703",
    "oro": "#c9a24d", "riga": "#2d2c32", "spento": "#85828a", "rosso_testo": "#ff7a68",
}
FONT = "Bahnschrift"


def mescola(a: str, b: str, t: float) -> str:
    """Colore intermedio tra a (t=0) e b (t=1)."""
    x, y = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#" + "".join(f"{round(p + (q - p) * t):02x}" for p, q in zip(x, y))


def applica_tema(root: tk.Tk) -> None:
    c = COL
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    bordi = {"bordercolor": c["bordo"], "lightcolor": c["carta"], "darkcolor": c["carta"]}
    st.configure(".", font=("Segoe UI", 10), background=c["sfondo"], foreground=c["testo"],
                 troughcolor=c["pozzo"], focuscolor=c["accento"], selectbackground=c["accento"],
                 selectforeground=c["su_ambra"], insertcolor=c["testo"], **bordi)
    st.configure("TFrame", background=c["sfondo"])
    st.configure("Card.TFrame", background=c["carta"], relief="solid", borderwidth=1)
    st.configure("Card.TLabel", background=c["carta"])
    st.configure("CardMuted.TLabel", background=c["carta"], foreground=c["grigio"])
    st.configure("CardTitle.TLabel", background=c["carta"], foreground=c["accento"], font=("Segoe UI Semibold", 12))
    st.configure("Big.TLabel", background=c["carta"], font=("Segoe UI Semibold", 13))
    st.configure("Muted.TLabel", foreground=c["grigio"])
    for s in ("Card.TCheckbutton", "Card.TRadiobutton"):
        st.configure(s, background=c["carta"], indicatorbackground=c["pozzo"], indicatorforeground=c["accento"],
                     upperbordercolor=c["spento"], lowerbordercolor=c["spento"])
        st.map(s, background=[("active", c["carta"])], indicatorbackground=[("selected", c["pozzo"])],
               indicatorforeground=[("selected", c["accento"])])

    st.configure("TButton", padding=(10, 5), background=c["controllo"], foreground=c["testo"],
                 bordercolor="#0c0b0e", lightcolor="#5c5b64", darkcolor="#2b2a30")
    st.map("TButton", background=[("pressed", c["pozzo"]), ("active", c["controllo_su"])],
           foreground=[("disabled", c["spento"])])
    for nome, fondo, sopra, testo in (("Accent", c["accento"], c["accento_scuro"], c["su_ambra"]),
                                      ("Stop", c["rosso"], c["rosso_scuro"], "#ffffff")):
        st.configure(f"{nome}.TButton", background=fondo, foreground=testo, font=("Segoe UI Semibold", 11),
                     padding=(14, 7), lightcolor=mescola(fondo, "#ffffff", .3), darkcolor=mescola(fondo, "#000000", .3))
        st.map(f"{nome}.TButton", background=[("disabled", c["controllo"]), ("active", sopra)],
               foreground=[("disabled", c["spento"])])

    # le schede sembrano i selettori dei canali dell'ampli: accesa = ambra
    st.configure("TNotebook", background=c["sfondo"], borderwidth=0, tabmargins=(0, 2, 0, 0))
    st.configure("TNotebook.Tab", padding=(16, 7), font=("Segoe UI Semibold", 10), background=c["carta"],
                 foreground=c["testo"], bordercolor="#0c0b0e", lightcolor=c["controllo"])
    st.map("TNotebook.Tab", background=[("selected", c["accento"]), ("active", c["controllo_su"])],
           foreground=[("selected", c["su_ambra"])], lightcolor=[("selected", c["accento_scuro"])],
           padding=[("selected", (16, 7))], expand=[("selected", (0, 0, 0, 0))])

    campi = {"fieldbackground": c["pozzo"], "foreground": c["testo"], "bordercolor": c["bordo"],
             "lightcolor": c["pozzo"], "darkcolor": c["pozzo"], "padding": 4}
    st.configure("TEntry", **campi)
    st.map("TEntry", bordercolor=[("focus", c["accento"])], lightcolor=[("focus", c["pozzo"])])
    st.configure("TCombobox", background=c["controllo"], arrowcolor=c["accento"], **campi)
    st.map("TCombobox", fieldbackground=[("readonly", c["pozzo"])], foreground=[("readonly", c["testo"])],
           selectbackground=[("readonly", c["pozzo"])], selectforeground=[("readonly", c["testo"])],
           background=[("active", c["controllo_su"])], bordercolor=[("focus", c["accento"])],
           lightcolor=[("focus", c["pozzo"])])
    st.configure("Treeview", rowheight=26, font=("Segoe UI", 10), background=c["carta"],
                 fieldbackground=c["carta"], foreground=c["testo"])
    st.configure("Treeview.Heading", font=("Segoe UI Semibold", 10), padding=(6, 4), background=c["controllo"],
                 foreground=c["testata2"], bordercolor=c["sfondo"], lightcolor=c["controllo"])
    st.map("Treeview.Heading", background=[("active", c["controllo_su"])])
    st.map("Treeview", background=[("selected", c["accento"])], foreground=[("selected", c["su_ambra"])])
    for o in ("Vertical", "Horizontal"):
        st.configure(f"{o}.TScrollbar", background=c["controllo"], troughcolor=c["pozzo"], arrowcolor=c["grigio"],
                     bordercolor=c["pozzo"], lightcolor=c["controllo"], darkcolor=c["controllo"])
        st.map(f"{o}.TScrollbar", background=[("disabled", c["pozzo"]), ("active", c["controllo_su"])])
    st.configure("Horizontal.TProgressbar", background=c["accento"], troughcolor=c["pozzo"],
                 bordercolor=c["bordo"], lightcolor=c["accento"], darkcolor=c["accento"])

    # parti che non sono ttk: tendine, caselle di testo, finestre secondarie
    for chiave, v in (("*TCombobox*Listbox.background", c["pozzo"]), ("*TCombobox*Listbox.foreground", c["testo"]),
                      ("*TCombobox*Listbox.selectBackground", c["accento"]),
                      ("*TCombobox*Listbox.selectForeground", c["su_ambra"]),
                      ("*Text.background", c["pozzo"]), ("*Text.foreground", c["testo"]),
                      ("*Text.insertBackground", c["testo"]), ("*Toplevel.background", c["sfondo"])):
        root.option_add(chiave, v)
    root.bind_class("Toplevel", "<Map>", lambda e: barra_scura(e.widget), add="+")
    root.after(10, lambda: barra_scura(root))


def barra_scura(finestra) -> None:
    """Barra del titolo scura (Windows 10/11); altrove non fa nulla."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(finestra.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)
    except Exception:  # noqa: BLE001 - è solo estetica
        pass


class Strumento:
    """Indicatore analogico a profilo ribassato: scala bianca 0-100 leggermente curva, custodia nera con vetro in
    plexiglas, indice rosso che scende dall'alto. Disegnato al triplo e rimpicciolito, così i bordi sono lisci."""
    K = 3

    def __init__(self, w, h):
        self.w, self.h = w, h
        k = self.K
        W, H = w * k, h * k
        self.x0, self.x1 = 30 * k, W - 34 * k          # estremi della scala (0 e 100)
        self.cima, self.fondo = 13 * k, H - 11 * k     # bordi del quadrante
        base = Image.new("RGB", (W, H), COL["testata"])
        d = ImageDraw.Draw(base)
        # custodia: plexiglas trasparente sul bordo, cornice nera dentro
        d.rounded_rectangle((0, 0, W - 1, H - 1), 5 * k, fill="#0a0a0c", outline="#8fa3b0", width=k)
        d.rounded_rectangle((3 * k, 3 * k, W - 1 - 3 * k, H - 1 - 3 * k), 3 * k, outline="#34424c", width=k)
        d.line((5 * k, 2 * k, W - 5 * k, 2 * k), fill="#d5e2ea", width=k)
        # quadrante bianco, bombato: i bordi sopra e sotto sono archi
        fx0, fx1 = 11 * k, W - 11 * k
        passi = range(0, 41)
        sopra = [(fx0 + (fx1 - fx0) * i / 40, self.cima + self._arco(i / 40)) for i in passi]
        sotto = [(x, self.fondo - 4 * k + self._arco(i / 40)) for i, (x, _) in zip(passi, sopra)]
        d.polygon(sopra + sotto[::-1], fill="#f4f3ee")
        # ombra ai lati (il quadrante è un cilindro) e sotto la cornice
        ombra = Image.new("L", (W, H), 0)
        o = ImageDraw.Draw(ombra)
        for x in range(fx0, fx1):
            t = abs(2 * (x - fx0) / (fx1 - fx0) - 1)
            o.line((x, 0, x, H), fill=int(95 * max(0.0, t - 0.55) ** 2 / 0.2))
        for y in range(self.cima, self.cima + 9 * k):
            o.line((0, y, W, y), fill=int(120 * (1 - (y - self.cima) / (9 * k))))
        maschera = Image.new("L", (W, H), 0)
        ImageDraw.Draw(maschera).polygon(sopra + sotto[::-1], fill=255)
        base.paste(Image.composite(Image.new("RGB", (W, H), "#1c1a16"), base, ombra), (0, 0), maschera)
        d = ImageDraw.Draw(base)
        # tacche ogni 5, più lunghe e spesse ogni 20
        car = self._carattere(15 * k)
        self.y_tacche = self.cima + 14 * k
        self.y_numeri = self.fondo - 17 * k
        for v in range(0, 101, 5):
            x, dy = self._x(v / 100), self._arco(self._u(v / 100))
            grande = v % 20 == 0
            alto = self.y_tacche + dy + (0 if grande else 2 * k)
            basso = self.y_numeri - 11 * k + dy - (0 if grande else 3 * k)
            s2 = (1.1 if grande else 0.55) * k
            d.rectangle((x - s2, alto, x + s2, basso), fill="#161513")
            if grande:
                d.text((x, self.y_numeri + dy), str(v), font=car, fill="#161513", anchor="mm")
        self.base = base
        # riflesso del vetro, sopra a tutto (anche all'indice)
        self.vetro = Image.new("L", (W, H), 0)
        v = ImageDraw.Draw(self.vetro)
        v.polygon([(4 * k, 4 * k), (W - 4 * k, 4 * k), (W - 4 * k, 12 * k), (W * 0.45, 19 * k), (4 * k, 34 * k)], fill=34)
        self.vetro = self.vetro.filter(ImageFilter.GaussianBlur(k))

    @staticmethod
    def _carattere(px):
        for nome in ("bahnschrift.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
            try:
                f = ImageFont.truetype(nome, px)
                if nome.startswith("bahn"):
                    f.set_variation_by_name("SemiBold")
                return f
            except (OSError, ValueError):
                continue
        return ImageFont.load_default(px)

    def _arco(self, u):
        """Curvatura del quadrante: al centro scende di 4 punti. u = posizione orizzontale da 0 a 1."""
        return 4 * self.K * (1 - (2 * u - 1) ** 2)

    def _x(self, livello):
        return self.x0 + (self.x1 - self.x0) * livello

    def _u(self, livello):
        fx0, fx1 = 11 * self.K, (self.w - 11) * self.K
        return (self._x(livello) - fx0) / (fx1 - fx0)

    def immagine(self, livello):
        k = self.K
        livello = max(0.0, min(1.0, livello))
        im = self.base.copy()
        x, dy = self._x(livello), self._arco(self._u(livello))
        punta = self.y_tacche + dy + 13 * k
        alto = self.y_tacche + dy - 6 * k
        forma = [(x - 6.5 * k, alto), (x + 6.5 * k, alto), (x, punta)]
        # ombra dell'indice sul quadrante
        om = Image.new("L", im.size, 0)
        o = ImageDraw.Draw(om)
        o.polygon([(a + 3 * k, b + 3 * k) for a, b in forma], fill=90)
        o.line((x + 3 * k, punta, x + 3 * k, self.y_numeri - 11 * k + dy), fill=50, width=k)
        im.paste("#000000", (0, 0), om.filter(ImageFilter.GaussianBlur(1.5 * k)))
        d = ImageDraw.Draw(im)
        d.line((x, 5 * k, x, alto), fill="#c8201a", width=2 * k)
        d.polygon(forma, fill="#d8261d")
        d.polygon([forma[0], (x, alto), (x, punta)], fill="#ee4436")       # faccia illuminata
        d.line((x, punta - k, x, self.y_numeri - 10 * k + dy), fill="#d8261d", width=k)
        r, py = 2.8 * k, self.fondo - 7.5 * k + dy                          # punto rosso sotto i numeri
        d.ellipse((x - r, py - r, x + r, py + r), fill="#d8261d")
        im.paste("#ffffff", (0, 0), self.vetro)
        return ImageTk.PhotoImage(im.reduce(k))


class Testata(tk.Canvas):
    """Frontale dell'amplificatore: marchio, spia e uno strumento analogico per la memoria di ogni scheda video."""
    ALTO, LARGO_MAX = 98, 520
    SPIA = {"spento": "#5a1a12", "attesa": "#f2a93b", "pronto": "#58e08a", "errore": "#ff4030"}

    def __init__(self, parent):
        super().__init__(parent, height=self._altezza(2), bg=COL["sfondo"], highlightthickness=0)
        self.righe = []        # [(nome, usata_MB, totale_MB)]
        self.livelli = []      # posizione dell'indice di ogni strumento, da 0 a 1
        self.velocita = []
        self.strumento = None  # tutti uguali: se ne disegna uno solo
        self.quadranti, self.foto, self.valori = [], [], []
        self.stato = "spento"
        self.lampeggio = False
        self._anim = None
        self.bind("<Configure>", lambda e: self.disegna())
        self._batti()

    def _altezza(self, n):
        return 20 + (self.ALTO + 36) * max(1, (n + 1) // 2)   # due strumenti per riga

    # ---- dati
    def mostra(self, rows):
        """rows = risultato di gpu_utils.gpu_memory()."""
        prima = [(r[0], r[2]) for r in self.righe]
        self.righe = [(f"GPU {i}  ·  {nome.replace('NVIDIA GeForce ', '')}", usata, totale)
                      for i, nome, usata, totale in rows]
        if prima != [(r[0], r[2]) for r in self.righe]:
            self.livelli = [0.0] * len(self.righe)
            self.velocita = [0.0] * len(self.righe)
            self.configure(height=self._altezza(len(self.righe)))
            self.disegna()
        for riga, item in zip(self.righe, self.valori):
            self.itemconfigure(item, text=self._testo(riga))
        if self._anim is None:
            self._muovi()

    def accendi(self, stato):
        self.stato = stato
        self._spia()

    # ---- animazione
    def _muovi(self):
        """L'indice ha l'inerzia di quelli veri: parte piano e si ferma dolcemente sul valore."""
        self._anim = None
        fermo = True
        for i, (_, usata, totale) in enumerate(self.righe):
            meta = min(1.0, usata / totale) if totale else 0.0
            if abs(meta - self.livelli[i]) < 0.001 and abs(self.velocita[i]) < 0.001:
                if self.livelli[i] == meta:
                    continue
                self.livelli[i], self.velocita[i] = meta, 0.0
            else:
                fermo = False
                self.velocita[i] = (self.velocita[i] + (meta - self.livelli[i]) * 0.07) * 0.62
                self.livelli[i] += self.velocita[i]
            self._indica(i)
        if not fermo:
            self._anim = self.after(40, self._muovi)

    def _indica(self, i):
        if i < len(self.quadranti) and self.strumento:
            self.foto[i] = self.strumento.immagine(self.livelli[i])
            self.itemconfigure(self.quadranti[i], image=self.foto[i])

    @staticmethod
    def _testo(riga):
        return f"{riga[1] / 1024:.1f} / {riga[2] / 1024:.0f} GB"

    def _batti(self):
        self.lampeggio = not self.lampeggio
        if self.stato == "attesa":
            self._spia()
        self.after(500, self._batti)

    def _spia(self):
        col = self.SPIA[self.stato]
        if self.stato == "attesa" and self.lampeggio:
            col = mescola(col, "#000000", 0.6)
        self.itemconfigure("alone", fill=mescola("#1b1a1e", col, 0.0 if self.stato == "spento" else 0.35))
        self.itemconfigure("gemma", fill=col)
        self.itemconfigure("riflesso", fill=mescola(col, "#ffffff", 0.55))

    # ---- disegno
    def _tondo(self, x0, y0, x1, y1, r, **k):
        p = []
        for cx, cy, a0 in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
            for a in range(a0, a0 + 91, 15):
                p += [cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))]
        return self.create_polygon(p, **k)

    def disegna(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50:
            return
        # mobile nero, pannello in grafite con luce dall'alto e filo dorato
        self._tondo(6, 5, w - 6, h - 1, 10, fill="#0b0a0d", outline="#37363c")
        x0, y0, x1, y1 = 14, 12, w - 14, h - 8
        for y in range(y0, y1):
            self.create_line(x0, y, x1, y, fill=mescola("#3a3940", "#1f1e23", (y - y0) / (y1 - y0)))
        self.create_rectangle(x0 + 4, y0 + 4, x1 - 4, y1 - 4, outline=COL["oro"])
        for x in (x0 + 15, x1 - 15):
            for y in (y0 + 15, y1 - 15):
                self.create_oval(x - 5, y - 5, x + 5, y + 5, fill="#77757e", outline="#0c0b0e")
                self.create_line(x - 3, y - 2, x + 3, y + 2, fill="#1d1c20", width=2)

        # marchio e spia
        cy = (y0 + y1) / 2
        self.create_text(x0 + 35, cy - 22, text="LAUNCHER", anchor="w", fill="#0b0a0d",
                         font=("Segoe UI Black", 25, "italic"))
        self.create_text(x0 + 33, cy - 24, text="LAUNCHER", anchor="w", fill="#d9b565",
                         font=("Segoe UI Black", 25, "italic"))
        self.create_text(x0 + 36, cy + 8, text="MODELLI LOCALI", anchor="w", fill=COL["testata2"], font=(FONT, 11))
        px, py = x0 + 46, cy + 35
        self.create_oval(px - 13, py - 13, px + 13, py + 13, outline="", tags="alone")
        self.create_oval(px - 9, py - 9, px + 9, py + 9, fill="#8d8b93", outline="#0c0b0e")
        self.create_oval(px - 6, py - 6, px + 6, py + 6, outline="#0c0b0e", tags="gemma")
        self.create_oval(px - 3, py - 4, px, py - 1, outline="", tags="riflesso")
        self.create_text(px + 20, py, text="MODELLO", anchor="w", fill=COL["testata2"], font=(FONT, 9))
        self._spia()

        # strumenti della memoria
        mx0, mx1 = x0 + 262, x1 - 30
        self.create_line(mx0 - 18, y0 + 16, mx0 - 18, y1 - 16, fill="#0f0e11")
        self.create_line(mx0 - 17, y0 + 16, mx0 - 17, y1 - 16, fill="#4b4a52")
        self.quadranti, self.valori, self.foto = [], [], []
        if not self.righe:
            self.create_text(mx0, cy, anchor="w", fill=COL["testata2"], font=(FONT, 11),
                             text="Leggo la memoria delle schede video…")
            return
        colonne = min(2, len(self.righe))
        passo = (mx1 - mx0 + 18) / colonne
        largo = int(max(180, min(self.LARGO_MAX, passo - 18)))
        if self.strumento is None or self.strumento.w != largo:
            self.strumento = Strumento(largo, self.ALTO)
        for i, riga in enumerate(self.righe):
            x = int(mx0 + (i % colonne) * passo)
            y = y0 + 9 + (i // colonne) * (self.ALTO + 36)
            self.create_text(x + 2, y + 8, anchor="w", text=riga[0], fill=COL["testo"], font=(FONT, 11))
            self.valori.append(self.create_text(x + largo - 2, y + 8, anchor="e", fill=COL["accento"],
                                                font=(FONT, 11, "bold"), text=self._testo(riga)))
            self.foto.append(None)
            self.quadranti.append(self.create_image(x, y + 18, anchor="nw"))
            self._indica(i)


class Manopola(tk.Canvas):
    """Manopola a scatti legata a una StringVar: si trascina, si gira con la rotella o con le frecce."""
    ARCO = 270

    def __init__(self, parent, var, valori, etichette, lato=96, bg=None):
        super().__init__(parent, width=lato + 34, height=lato, bg=bg or COL["carta"], highlightthickness=0,
                         cursor="hand2", takefocus=1)
        self.var, self.valori, self.etichette, self.lato = var, valori, etichette, lato
        self.traccia = var.trace_add("write", lambda *_: self.disegna())
        self.bind("<Button-1>", self._punta)
        self.bind("<B1-Motion>", self._punta)
        self.bind("<MouseWheel>", lambda e: self._scatta(1 if e.delta > 0 else -1))
        for tasto, d in (("<Up>", 1), ("<Right>", 1), ("<Down>", -1), ("<Left>", -1)):
            self.bind(tasto, lambda e, d=d: self._scatta(d))
        self.bind("<FocusIn>", lambda e: self.disegna())
        self.bind("<FocusOut>", lambda e: self.disegna())
        self.disegna()

    def _indice(self):
        """Scatto più vicino al valore attuale (che può anche essere scritto a mano)."""
        try:
            v = float(self.var.get())
        except (ValueError, tk.TclError):
            return 0
        return min(range(len(self.valori)), key=lambda i: abs(float(self.valori[i]) - v))

    def _angolo(self, i):
        return math.radians(-90 - self.ARCO / 2 + self.ARCO * i / (len(self.valori) - 1))

    def _scatta(self, d):
        self.var.set(self.valori[max(0, min(len(self.valori) - 1, self._indice() + d))])
        return "break"

    def _punta(self, e):
        self.focus_set()
        dx, dy = e.x - (self.lato + 34) / 2, e.y - self.lato / 2 - 3
        if math.hypot(dx, dy) < 5:
            return
        a = math.atan2(dy, dx)
        i = min(range(len(self.valori)), key=lambda k: abs(math.remainder(a - self._angolo(k), 2 * math.pi)))
        if self.valori[i] != self.var.get():
            self.var.set(self.valori[i])

    def disegna(self):
        self.delete("all")
        cx, cy, r = (self.lato + 34) / 2, self.lato / 2 + 3, self.lato * 0.27
        sel = self._indice()
        for i, t in enumerate(self.etichette):
            a = self._angolo(i)
            c, s = math.cos(a), math.sin(a)
            col = COL["accento"] if i == sel else COL["testata2"]
            self.create_line(cx + c * (r + 4), cy + s * (r + 4), cx + c * (r + 8), cy + s * (r + 8), fill=col, width=2)
            self.create_text(cx + c * (r + 20), cy + s * (r + 15), text=t, fill=col,
                             font=(FONT, 9, "bold" if i == sel else "normal"))
        if self.focus_get() is self:
            self.create_oval(cx - r - 2, cy - r - 2, cx + r + 2, cy + r + 2, outline=COL["accento"])
        self.create_oval(cx - r + 1, cy - r + 3, cx + r + 2, cy + r + 4, fill="#141317", outline="")
        for k in range(12):   # corpo avorio, illuminato dall'alto
            q = r * (1 - k * 0.055)
            self.create_oval(cx - q, cy - q - k * 0.25, cx + q, cy + q - k * 0.25, outline="",
                             fill=mescola("#8f8466", "#efe6cc", k / 11))
        a = self._angolo(sel)
        self.create_line(cx + math.cos(a) * r * 0.25, cy + math.sin(a) * r * 0.25,
                         cx + math.cos(a) * r * 0.92, cy + math.sin(a) * r * 0.92, fill="#1d1610", width=3)
