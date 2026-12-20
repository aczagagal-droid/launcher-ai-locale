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
    """Indicatore da pannello a profilo ribassato: cornice nera, vetro, fascia dei numeri in rilievo, tacche, banda
    verde/gialla/rossa e lancetta rossa sottile. Scala 0-100 %. Disegnato al triplo e rimpicciolito: bordi lisci."""
    K = 3
    BANDA = ((0, 70, "#12a046"), (70, 85, "#f7dc1c"), (85, 100, "#e8391c"))

    def __init__(self, w, h):
        self.w, self.h = w, h
        k = self.K
        W, H = w * k, h * k
        self.v0, self.v1 = 12 * k, W - 12 * k          # finestra di vetro
        self.f0, self.f1 = 18 * k, W - 18 * k          # quadrante bianco
        self.x0, self.x1 = 40 * k, W - 40 * k          # estremi della scala (0 e 100)
        base = Image.new("RGB", (W, H), COL["testata"])
        d = ImageDraw.Draw(base)
        d.rounded_rectangle((0, 0, W - 1, H - 1), 3 * k, fill="#0b0b0d", outline="#2e2e33", width=k)
        # finestra: interno scuro con riflessi, filo chiaro del plexiglas
        d.polygon(self._fascia(7 * k, H - 9 * k, self.v0, self.v1), fill="#1d1d20")
        for a, b, col in ((0.03, 0.26, "#2b3036"), (0.62, 0.65, "#4a4a4c"), (0.72, 0.86, "#2a2a33")):
            xa, xb = (self.v0 + (self.v1 - self.v0) * q for q in (a, b))
            d.rectangle((xa, 8 * k, xb, 20 * k), fill=col)
        y1, y2, y3 = 17 * k, 33 * k, H - 13 * k        # inizio fascia numeri, gradino, fondo del quadrante
        self.y_num, self.y_gradino = (y1 + y2) / 2, y2
        d.polygon(self._fascia(y1, y3, self.f0, self.f1), fill="#f6f6f4")
        d.polygon(self._fascia(y1, y2, self.f0 + 6 * k, self.f1 - 6 * k), fill="#dfe3e4")
        self._curva(d, y1, self.f0, self.f1, "#ffffff", k)
        self._curva(d, y2, self.f0 + 6 * k, self.f1 - 6 * k, "#8d9294", k)
        self._curva(d, y2 + k, self.f0 + 6 * k, self.f1 - 6 * k, "#c4c8c9", k)
        # banda colorata
        bb = y3 - 2 * k
        ba = bb - 7 * k
        for a, b, col in self.BANDA:
            d.polygon(self._fascia(ba, bb, self._x(a / 100), self._x(b / 100)), fill=col)
        # tacche: fini ogni 2, medie ogni 10, forti ogni 20
        for v in range(0, 101, 2):
            x = self._x(v / 100)
            s2, alto = (0.7 * k, 0) if v % 20 == 0 else (0.45 * k, 0) if v % 10 == 0 else (0.2 * k, 3 * k)
            dy = self._arco(x)
            d.rectangle((x - s2, y2 + 2 * k + dy, x + s2, ba - alto + dy), fill="#1a1a1a" if v % 10 == 0 else "#77797a")
        car = self._carattere(13 * k)
        for v in range(0, 101, 20):
            x = self._x(v / 100)
            d.text((x, self.y_num + self._arco(x)), str(v), font=car, fill="#2a2c2d", anchor="mm")
        x = self._x(0.5)
        d.text((x, self.y_num + self._arco(x)), "%", font=self._carattere(11 * k), fill="#4a4d4e", anchor="mm")
        # ombra ai lati del quadrante
        ombra = Image.new("L", (W, H), 0)
        o = ImageDraw.Draw(ombra)
        for x in range(self.f0, self.f1):
            t = abs(2 * (x - self.f0) / (self.f1 - self.f0) - 1)
            o.line((x, y1, x, y3 + 4 * k), fill=int(70 * max(0.0, t - 0.8) / 0.2))
        base.paste("#000000", (0, 0), ombra)
        d = ImageDraw.Draw(base)
        bordo = self._fascia(7 * k, H - 9 * k, self.v0, self.v1)
        d.line(bordo + bordo[:1], fill="#8b8b84", width=k)
        self.base = base
        self.vetro = Image.new("L", (W, H), 0)         # riflesso, sopra anche alla lancetta
        ImageDraw.Draw(self.vetro).polygon(
            [(self.v0, 8 * k), (W * 0.62, 8 * k), (W * 0.5, 22 * k), (self.v0, 30 * k)], fill=26)
        self.vetro = self.vetro.filter(ImageFilter.GaussianBlur(k))

    def _fascia(self, alto, basso, xa, xb):
        """Striscia con i bordi curvi, da xa a xb."""
        xs = [xa + (xb - xa) * i / 30 for i in range(31)]
        return [(x, alto + self._arco(x)) for x in xs] + [(x, basso + self._arco(x)) for x in reversed(xs)]

    def _curva(self, d, y, xa, xb, colore, spessore):
        d.line(self._fascia(y, y, xa, xb)[:31], fill=colore, width=spessore)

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

    def _arco(self, x):
        """Curvatura del quadrante: al centro scende di 3 punti."""
        u = 2 * x / (self.w * self.K) - 1
        return 3 * self.K * (1 - u * u)

    def _x(self, livello):
        return self.x0 + (self.x1 - self.x0) * livello

    def immagine(self, livello):
        k = self.K
        im = self.base.copy()
        x = self._x(max(0.0, min(1.0, livello)))
        dy = self._arco(x)
        alto, basso = 10 * k + dy, self.y_gradino + 7 * k + dy
        om = Image.new("L", im.size, 0)
        ImageDraw.Draw(om).line((x + 2.5 * k, alto + 8 * k, x + 2.5 * k, basso + k), fill=110, width=2 * k)
        im.paste("#000000", (0, 0), om.filter(ImageFilter.GaussianBlur(k)))
        d = ImageDraw.Draw(im)
        d.rectangle((x - 1.1 * k, alto, x + 1.1 * k, basso), fill="#c4122a")
        d.rectangle((x - 1.1 * k, alto, x - 0.4 * k, basso), fill="#ea3a4c")
        im.paste("#ffffff", (0, 0), self.vetro)
        return ImageTk.PhotoImage(im.reduce(k))


class Testata(tk.Canvas):
    """Frontale dell'amplificatore: marchio, spia e gli strumenti (schede video, processore, RAM)."""
    ALTO, LARGO_MAX = 68, 520
    RIGA = ALTO + 25       # strumento più la scritta sopra
    SPIA = {"spento": "#5a1a12", "attesa": "#f2a93b", "pronto": "#58e08a", "errore": "#ff4030"}

    def __init__(self, parent):
        super().__init__(parent, height=self._altezza(4), bg=COL["sfondo"], highlightthickness=0)
        self.righe = []        # [(nome, livello da 0 a 1, testo)]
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
        return 30 + self.RIGA * max(1, (n + 1) // 2)   # due strumenti per riga

    # ---- dati
    def mostra(self, righe):
        """righe = [(nome, livello da 0 a 1, testo del valore)], uno strumento per riga."""
        prima = [r[0] for r in self.righe]
        self.righe = list(righe)
        if prima != [r[0] for r in self.righe]:
            self.livelli = [0.0] * len(self.righe)
            self.velocita = [0.0] * len(self.righe)
            self.configure(height=self._altezza(len(self.righe)))
            self.disegna()
        for riga, item in zip(self.righe, self.valori):
            self.itemconfigure(item, text=riga[2])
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
        for i, (_, livello, _) in enumerate(self.righe):
            meta = max(0.0, min(1.0, livello))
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

        # strumenti
        mx0, mx1 = x0 + 262, x1 - 30
        self.create_line(mx0 - 18, y0 + 16, mx0 - 18, y1 - 16, fill="#0f0e11")
        self.create_line(mx0 - 17, y0 + 16, mx0 - 17, y1 - 16, fill="#4b4a52")
        self.quadranti, self.valori, self.foto = [], [], []
        if not self.righe:
            self.create_text(mx0, cy, anchor="w", fill=COL["testata2"], font=(FONT, 11),
                             text="Leggo i carichi del computer…")
            return
        colonne = min(2, len(self.righe))
        passo = (mx1 - mx0 + 18) / colonne
        largo = int(max(180, min(self.LARGO_MAX, passo - 18)))
        if self.strumento is None or self.strumento.w != largo:
            self.strumento = Strumento(largo, self.ALTO)
        for i, riga in enumerate(self.righe):
            x = int(mx0 + (i % colonne) * passo)
            y = y0 + 8 + (i // colonne) * self.RIGA
            self.create_text(x + 2, y + 8, anchor="w", text=riga[0], fill=COL["testo"], font=(FONT, 11))
            self.valori.append(self.create_text(x + largo - 2, y + 8, anchor="e", fill=COL["accento"],
                                                font=(FONT, 11, "bold"), text=riga[2]))
            self.foto.append(None)
            self.quadranti.append(self.create_image(x, y + 18, anchor="nw"))
            self._indica(i)


class Manopola(tk.Canvas):
    """Manopola a scatti legata a una StringVar: si trascina, si gira con la rotella o con le frecce.

    Corpo nero zigrinato, cappuccio in alluminio tornito, tacca bianca. La luce viene dall'alto a sinistra e resta
    ferma mentre la manopola gira, come su una vera. Disegnata al quadruplo e rimpicciolita."""
    ARCO, K, RAGGIO, DENTI = 270, 4, 31, 30
    LUCE = math.radians(-125)

    def __init__(self, parent, var, valori, etichette, lato=102, bg=None):
        self.fondo = bg or COL["carta"]
        super().__init__(parent, width=lato + 38, height=lato, bg=self.fondo, highlightthickness=0,
                         cursor="hand2", takefocus=1)
        self.var, self.valori, self.etichette, self.lato = var, valori, etichette, lato
        self.cx, self.cy = (lato + 38) // 2, lato // 2 + 4
        self.scelto = self._indice()
        self.angolo = self._angolo(self.scelto)
        self._anim = None
        self._base, self._cappuccio = self._fermo()
        self.figura = self.create_image(0, 0, anchor="nw")
        self.scritte = []
        for i, t in enumerate(etichette):
            a = self._angolo(i)
            self.scritte.append(self.create_text(self.cx + math.cos(a) * (self.RAGGIO + 23),
                                                 self.cy + math.sin(a) * (self.RAGGIO + 17), text=t))
        traccia = var.trace_add("write", lambda *_: self._cambiato())
        self.bind("<Button-1>", self._punta)
        self.bind("<B1-Motion>", self._punta)
        self.bind("<MouseWheel>", lambda e: self._scatta(1 if e.delta > 0 else -1))
        for tasto, d in (("<Up>", 1), ("<Right>", 1), ("<Down>", -1), ("<Left>", -1)):
            self.bind(tasto, lambda e, d=d: self._scatta(d))
        self.bind("<FocusIn>", lambda e: self.disegna())
        self.bind("<FocusOut>", lambda e: self.disegna())
        self.bind("<Destroy>", lambda e: var.trace_remove("write", traccia))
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
        dx, dy = e.x - self.cx, e.y - self.cy
        if math.hypot(dx, dy) < 5:
            return
        a = math.atan2(dy, dx)
        i = min(range(len(self.valori)), key=lambda k: abs(math.remainder(a - self._angolo(k), 2 * math.pi)))
        if self.valori[i] != self.var.get():
            self.var.set(self.valori[i])

    # ---- movimento
    def _cambiato(self):
        self.scelto = self._indice()
        if self._anim is None:
            self._gira()

    def _gira(self):
        """Porta la manopola sullo scatto scelto in circa un decimo di secondo."""
        self._anim = None
        manca = self._angolo(self.scelto) - self.angolo
        if abs(manca) < 0.02:
            self.angolo = self._angolo(self.scelto)
        else:
            self.angolo += manca * 0.4
            self._anim = self.after(16, self._gira)
        self.disegna()

    # ---- disegno
    def _cerchio(self, d, r, dy=0.0, **k):
        x, y, r = self.cx * self.K, (self.cy + dy) * self.K, r * self.K
        d.ellipse((x - r, y - r, x + r, y + r), **k)

    def _fermo(self):
        """Parti che non girano: pannello con incavo e ombra, e il cappuccio di alluminio (la luce è fissa)."""
        k, R = self.K, self.RAGGIO
        dim = (int(self["width"]) * k, int(self["height"]) * k)
        base = Image.new("RGB", dim, self.fondo)
        ombra = Image.new("L", dim, 0)
        d = ImageDraw.Draw(ombra)
        x, y = (self.cx + 3) * k, (self.cy + 5) * k
        d.ellipse((x - R * k, y - R * k, x + R * k, y + R * k), fill=190)
        base.paste("#000000", (0, 0), ombra.filter(ImageFilter.GaussianBlur(3.2 * k)))
        self._cerchio(ImageDraw.Draw(base), R + 1.6, fill="#0c0b0e")

        # alluminio tornito: riflessi a ventaglio in due direzioni opposte e righe sottili del tornio
        cap = Image.new("RGBA", dim, (0, 0, 0, 0))
        d = ImageDraw.Draw(cap)
        rc, cx, cy = R * 0.6, self.cx * k, self.cy * k
        for g in range(0, 720):
            a = math.radians(g / 2)
            q = abs(math.cos(a - self.LUCE))
            v = 0.42 + 0.50 * q ** 5 + 0.16 * abs(math.cos(a - self.LUCE - 1.15)) ** 14
            col = mescola("#3f4144", "#fdfdfb", min(1.0, v))
            r = rc * k
            d.polygon([(cx, cy), (cx + math.cos(a) * r, cy + math.sin(a) * r),
                       (cx + math.cos(a + 0.012) * r, cy + math.sin(a + 0.012) * r)], fill=col)
        righe = Image.new("RGBA", dim, (0, 0, 0, 0))
        d = ImageDraw.Draw(righe)
        for n in range(1, int(rc * 2)):
            self._cerchio(d, n / 2, outline=(0, 0, 0, 26) if n % 2 else (255, 255, 255, 26))
        cap.alpha_composite(righe)
        d = ImageDraw.Draw(cap)
        # smusso lucido: chiaro verso la luce, scuro dalla parte opposta
        g0 = math.degrees(self.LUCE)
        r = rc * k
        riq = (cx - r, cy - r, cx + r, cy + r)
        d.ellipse(riq, outline="#6d6f72", width=k)
        d.arc(riq, g0 - 75, g0 + 75, fill="#ffffff", width=k)
        d.arc(riq, g0 + 110, g0 + 250, fill="#2a2b2d", width=k)
        return base, cap

    def disegna(self):
        k, R = self.K, self.RAGGIO
        im = self._base.copy()
        d = ImageDraw.Draw(im)
        cx, cy = self.cx * k, self.cy * k

        def punto(a, r):
            return cx + math.cos(a) * r * k, cy + math.sin(a) * r * k

        # tacche serigrafate sul pannello
        for i in range(len(self.etichette)):
            a = self._angolo(i)
            acceso = i == self.scelto
            d.line((*punto(a, R + 4), *punto(a, R + 9)), width=round((2.2 if acceso else 1.5) * k),
                   fill=COL["accento"] if acceso else COL["testata2"])
        if self.focus_get() is self:
            self._cerchio(d, R + 2.4, outline=COL["accento"], width=k)

        # corpo zigrinato: ogni spicchio prende luce secondo la sua inclinazione
        passi = self.DENTI * 10
        bordo = []
        for n in range(passi + 1):
            a = self.angolo + 2 * math.pi * n / passi
            f = self.DENTI * 2 * math.pi * n / passi
            bordo.append((a, R - 0.9 * (0.5 - 0.5 * math.cos(f)), f))
        for (a0, r0, f), (a1, r1, _) in zip(bordo, bordo[1:]):
            normale = a0 + 0.95 * math.sin(f)
            luce = max(0.0, math.cos(normale - self.LUCE))
            controluce = max(0.0, math.cos(normale - self.LUCE - math.pi)) * 0.10
            col = mescola("#08080a", "#a9abb2", min(1.0, 0.05 + 0.34 * luce + 0.42 * luce ** 9 + controluce))
            d.polygon([punto(a0, R * 0.7), punto(a0, r0), punto(a1, r1), punto(a1, R * 0.7)], fill=col)
        # spalla superiore, liscia e leggermente lucida
        for n in range(14):
            self._cerchio(d, R * 0.83 - n * 0.35, dy=-0.02 * n, fill=mescola("#34353a", "#141417", n / 13))
        riq = (cx - R * 0.83 * k, cy - R * 0.83 * k, cx + R * 0.83 * k, cy + R * 0.83 * k)
        g0 = math.degrees(self.LUCE)
        d.arc(riq, g0 - 60, g0 + 60, fill="#85878e", width=round(0.7 * k))

        # tacca bianca sul corpo
        a = self.angolo
        largo = 2.6 * k
        p0, p1 = punto(a, R * 0.66), punto(a, R * 0.95)
        d.line((*p0, *p1), fill="#f7f5ee", width=round(largo))
        for q in (p0, p1):
            d.ellipse((q[0] - largo / 2, q[1] - largo / 2, q[0] + largo / 2, q[1] + largo / 2), fill="#f7f5ee")
        self._cerchio(d, R * 0.6 + 1.1, fill="#060607")                    # fessura attorno al cappuccio
        im.paste(self._cappuccio, (0, 0), self._cappuccio)
        # incisione sul cappuccio, con il filo di luce sul bordo
        d = ImageDraw.Draw(im)
        ox, oy = -math.sin(a) * 0.9 * k, math.cos(a) * 0.9 * k
        p0, p1 = punto(a, R * 0.24), punto(a, R * 0.54)
        d.line((p0[0] + ox, p0[1] + oy, p1[0] + ox, p1[1] + oy), fill="#f4f4f2", width=k)
        d.line((*p0, *p1), fill="#1b1c1e", width=round(1.5 * k))

        self.foto = ImageTk.PhotoImage(im.reduce(k))
        self.itemconfigure(self.figura, image=self.foto)
        for i, t in enumerate(self.scritte):
            acceso = i == self.scelto
            self.itemconfigure(t, fill=COL["accento"] if acceso else COL["testata2"],
                               font=(FONT, 9, "bold" if acceso else "normal"))
