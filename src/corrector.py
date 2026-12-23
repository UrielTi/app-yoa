"""Corrector de nombres de productos (accesorios de celular).

Convierte lo que se escribe rápido —en minúsculas o con errores— en un nombre limpio
y lo separa en TIPO de producto y REFERENCIAS a las que sirve:

    «estuche silicon a15»        → Estuche Silicon A15        (tipo «Estuche Silicon», refs [A15])
    «blindado iphone 18»         → Vidrio Blindado iPhone 18  (tipo «Vidrio Blindado», refs [iPhone 18])
    «vidrio samsum a15 a25 a35»  → Vidrio Samsung A15 / Samsung A25 / Samsung A35

Sin dependencias: diccionario propio + parecido de palabras (difflib) para los errores.
"""
import difflib
import re
import unicodedata


def _n(s: str) -> str:
    """Minúsculas y sin tildes."""
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


# palabra normalizada → cómo se escribe bien. Forman el TIPO de producto.
PALABRAS = {
    # protectores de pantalla
    "vidrio": "Vidrio", "templado": "Templado", "blindado": "Blindado", "antiespia": "Antiespía",
    "privacidad": "Privacidad", "ceramico": "Cerámico", "ceramica": "Cerámica", "curvo": "Curvo",
    "mate": "Mate", "hidrogel": "Hidrogel", "lamina": "Lámina", "protector": "Protector", "pantalla": "Pantalla",
    "completo": "Completo", "full": "Full", "glue": "Glue", "antirreflejo": "Antirreflejo",
    # estuches
    "estuche": "Estuche", "silicon": "Silicon", "silicona": "Silicona", "transparente": "Transparente",
    "antigolpe": "Antigolpe", "antigolpes": "Antigolpes", "magsafe": "MagSafe", "cuero": "Cuero", "lujo": "Lujo",
    "acrilico": "Acrílico", "forro": "Forro", "funda": "Funda", "billetera": "Billetera", "rigido": "Rígido",
    "brillante": "Brillante", "brillos": "Brillos", "diseno": "Diseño", "camara": "Cámara", "lente": "Lente",
    # carga y cables
    "cargador": "Cargador", "carro": "Carro", "inalambrico": "Inalámbrico", "inalambrica": "Inalámbrica",
    "rapido": "Rápido", "cable": "Cable", "usb": "USB", "lightning": "Lightning", "adaptador": "Adaptador",
    "convertidor": "Convertidor", "cubo": "Cubo", "tipoc": "Tipo C", "microusb": "Micro USB", "original": "Original",
    "powerbank": "Powerbank", "bateria": "Batería", "portatil": "Portátil", "magnetico": "Magnético",
    # audio y otros
    "audifonos": "Audífonos", "auriculares": "Auriculares", "airpods": "AirPods", "diadema": "Diadema",
    "parlante": "Parlante", "microfono": "Micrófono", "manos": "Manos", "libres": "Libres",
    "soporte": "Soporte", "base": "Base", "reloj": "Reloj", "smartwatch": "Smartwatch", "manilla": "Manilla",
    "pulso": "Pulso", "correa": "Correa", "memoria": "Memoria", "micro": "Micro", "sd": "SD",
    "anillo": "Anillo", "popsocket": "PopSocket", "lapiz": "Lápiz", "tactil": "Táctil", "tripode": "Trípode",
    "selfie": "Selfie", "aro": "Aro", "luz": "Luz", "control": "Control", "gamer": "Gamer", "llavero": "Llavero",
    "sticker": "Sticker", "skin": "Skin", "mouse": "Mouse", "teclado": "Teclado", "tablet": "Tablet",
    # colores
    "negro": "Negro", "blanco": "Blanco", "rojo": "Rojo", "azul": "Azul", "rosado": "Rosado", "rosa": "Rosa",
    "morado": "Morado", "lila": "Lila", "verde": "Verde", "amarillo": "Amarillo", "gris": "Gris",
    "dorado": "Dorado", "plateado": "Plateado", "naranja": "Naranja", "cafe": "Café", "beige": "Beige",
}
# palabras de enlace: siempre en minúscula («Estuche de Cuero», no «Estuche De Cuero»)
CONECTORES = {w: w for w in ("de", "del", "para", "con", "sin", "en", "a", "al", "el", "la", "los", "las",
                             "por", "o", "un", "una", "tipo")}
CONECTORES.pop("tipo")   # «tipo c» se une antes; «tipo» suelto es palabra

# marcas y líneas: empiezan las REFERENCIAS
MARCAS = {
    "iphone": "iPhone", "ipad": "iPad", "apple": "Apple", "samsung": "Samsung", "galaxy": "Galaxy",
    "xiaomi": "Xiaomi", "redmi": "Redmi", "poco": "Poco", "motorola": "Motorola", "moto": "Moto",
    "huawei": "Huawei", "honor": "Honor", "oppo": "Oppo", "realme": "Realme", "tecno": "Tecno",
    "infinix": "Infinix", "nokia": "Nokia", "pixel": "Pixel", "google": "Google", "vivo": "Vivo",
    "zte": "ZTE", "lg": "LG", "alcatel": "Alcatel", "itel": "Itel", "jbl": "JBL", "sony": "Sony", "oneplus": "OnePlus",
}
SERIES = {"note": "Note", "edge": "Edge", "reno": "Reno", "nova": "Nova", "spark": "Spark", "camon": "Camon",
          "hot": "Hot", "smart": "Smart", "blade": "Blade", "find": "Find"}
SUFIJOS = {"pro": "Pro", "max": "Max", "plus": "Plus", "ultra": "Ultra", "mini": "Mini", "lite": "Lite",
           "se": "SE", "fe": "FE", "neo": "Neo", "prime": "Prime", "power": "Power", "play": "Play",
           "5g": "5G", "4g": "4G", "air": "Air", "fold": "Fold", "flip": "Flip", "promax": "Pro Max"}

# errores frecuentes que el parecido de palabras no alcanza
ERRORES = {
    "ifone": "iphone", "iphon": "iphone", "aiphone": "iphone", "aifon": "iphone", "ifon": "iphone", "iph": "iphone",
    "samsum": "samsung", "samsun": "samsung", "sansung": "samsung", "samgung": "samsung", "samnsung": "samsung", "sam": "samsung",
    "xiomi": "xiaomi", "xaomi": "xiaomi", "shaomi": "xiaomi", "xiami": "xiaomi", "hawei": "huawei", "huawuei": "huawei",
    "motorla": "motorola", "bidrio": "vidrio", "vidro": "vidrio", "vdrio": "vidrio", "blindao": "blindado",
    "antiespias": "antiespia", "antiespi": "antiespia", "antispia": "antiespia", "antiespya": "antiespia",
    "estuhe": "estuche", "estuchi": "estuche", "estucje": "estuche", "silicone": "silicon", "silicom": "silicon",
    "cargado": "cargador", "cargdor": "cargador", "cabel": "cable", "cavle": "cable", "audifono": "audifonos",
    "power": "power", "powerbanck": "powerbank", "ceramica": "ceramica", "templao": "templado",
}

# sin «Vidrio» o «Estuche» escrito, estas palabras dicen cuál es
IMPLICA_VIDRIO = {"blindado", "templado", "antiespia", "privacidad", "ceramico", "ceramica", "curvo", "9d", "21d", "5d", "100d"}
IMPLICA_ESTUCHE = {"silicon", "silicona", "transparente", "antigolpe", "antigolpes", "cuero", "billetera", "acrilico", "rigido"}
SUSTANTIVOS = {"vidrio", "protector", "lamina", "hidrogel", "estuche", "forro", "funda", "cargador", "cable", "adaptador",
               "convertidor", "cubo", "audifonos", "auriculares", "airpods", "diadema", "parlante", "microfono", "powerbank",
               "bateria", "soporte", "base", "reloj", "smartwatch", "manilla", "pulso", "correa", "memoria", "anillo",
               "popsocket", "lapiz", "tripode", "aro", "control", "llavero", "sticker", "skin", "mouse", "teclado", "tablet"}

_VOCAB = list(PALABRAS) + list(MARCAS) + list(SERIES) + [s for s in SUFIJOS if not any(c.isdigit() for c in s)]
_MEDIDA = re.compile(r"^(\d+(?:[.,]\d+)?)(w|mah|gb|tb|mm|m|d|v|a|cm)$")
_MODELO = re.compile(r"^[a-z]{0,3}\d{1,4}[a-z]{0,2}$")


def _medida(m: re.Match) -> str:
    num, u = m.group(1), m.group(2)
    return num + {"w": "W", "mah": " mAh", "gb": "GB", "tb": "TB", "mm": "mm", "m": "m", "d": "D", "v": "V", "a": "A", "cm": "cm"}[u]


def _preparar(texto: str):
    """Separa en fichas y une las palabras compuestas: «tipo c», «power bank», «15promax», «20 w»…"""
    t = _n(texto)
    t = re.sub(r"\b(tipo|type)\s*-?\s*c\b", " tipoc ", t)
    t = re.sub(r"\bmicro\s*-?\s*usb\b", " microusb ", t)
    t = re.sub(r"\bpower\s*-?\s*bank\b", " powerbank ", t)
    t = re.sub(r"\banti\s*-?\s*esp[iy]as?\b", " antiespia ", t)
    t = re.sub(r"\banti\s*-?\s*golpes?\b", " antigolpe ", t)
    t = re.sub(r"\bmanos\s*libres\b", " manos libres ", t)
    t = re.sub(r"\bpro\s*max\b", " promax ", t)
    t = re.sub(r"(\d)\s*(mah|w|gb|tb|mm|metros?|cm)\b", lambda m: m.group(1) + ("m" if m.group(2).startswith("metro") else m.group(2)), t)
    t = re.sub(r"(\d)(pro|max|plus|ultra|mini|lite|promax|fe|se)\b", r"\1 \2", t)
    t = re.sub(r"([a-z]{3,})(\d)", r"\1 \2", t)            # «iphone15» → «iphone 15» (A15 sigue junto)
    fichas = []
    for parte in re.findall(r"[a-z0-9]+(?:[.,][0-9]+)?|[/,+&]", t):
        fichas.append("/" if parte in {",", "+", "&"} else parte)
    return fichas


def _palabra(f: str):
    """Corrige una palabra (sin números). → (normalizada correcta, hubo_error)"""
    if f in PALABRAS or f in MARCAS or f in SERIES or f in SUFIJOS or f in CONECTORES:
        return f, False
    if f in ERRORES:
        return ERRORES[f], True
    if f.endswith("s") and f[:-1] in PALABRAS:                # vidrios, estuches
        return f[:-1], False
    if f.endswith("es") and f[:-2] in PALABRAS:               # cargadores
        return f[:-2], False
    if len(f) >= 4:
        cerca = difflib.get_close_matches(f, _VOCAB, n=1, cutoff=0.8)
        if cerca:
            return cerca[0], True
    return f, False


def _bonito(f: str) -> str:
    return PALABRAS.get(f) or MARCAS.get(f) or SERIES.get(f) or SUFIJOS.get(f) or CONECTORES.get(f) or f.capitalize()


def interpretar(texto: str, tipos_conocidos=(), refs_conocidas=()):
    """Devuelve {nombre, tipo, refs, correcciones, agregado}. `tipos_conocidos` y `refs_conocidas`
    son los del inventario: si coincide uno, se usa tal cual está escrito allí."""
    original = " ".join(str(texto or "").split())
    fichas = _preparar(original)
    if not fichas:
        return {"original": original, "nombre": "", "tipo": "", "refs": [], "correcciones": [], "agregado": None}

    correcciones = []
    tipo_n, tipo, refs = [], [], []     # tipo_n: palabras normalizadas del tipo
    marca, serie, actual = [], None, None

    def cerrar():
        nonlocal actual
        if actual:
            refs.append(" ".join(actual))
        actual = None

    for i, f in enumerate(fichas):
        if f == "/" or f == "y":
            cerrar()
            continue
        m = _MEDIDA.match(f)
        if m:
            tipo_n.append(f); tipo.append(_medida(m))          # 20W, 9D, 10000 mAh van en el tipo
            continue
        # un número solo de 3 o más cifras sin marca antes no es un celular: «estuche 360», «cable 100»
        es_numero_tipo = f.isdigit() and len(f) >= 3 and not marca and not serie
        if _MODELO.match(f) and any(c.isdigit() for c in f) and not es_numero_tipo:  # A15, 13, S24 → una referencia nueva
            cerrar()
            actual = [*marca, *([serie] if serie else []), f.upper()]
            serie = None
            continue
        palabra, error = _palabra(f) if not any(c.isdigit() for c in f) else (f, False)
        if error:
            correcciones.append([f, _bonito(palabra)])
        if palabra in MARCAS:
            if actual is not None:           # otra marca después de una referencia: empieza de nuevo
                cerrar()
                marca = []
            marca.append(MARCAS[palabra])    # «samsung galaxy» se juntan
            continue
        sigue_modelo = i + 1 < len(fichas) and _MODELO.match(fichas[i + 1]) and any(c.isdigit() for c in fichas[i + 1])
        if palabra in SERIES and (marca or actual is not None or sigue_modelo):
            serie = SERIES[palabra]          # «redmi note 13»
            continue
        if palabra in SUFIJOS and actual is not None:
            actual.append(SUFIJOS[palabra])  # «15 pro max»
            continue
        if palabra in SUFIJOS and marca:
            marca.append(SUFIJOS[palabra])
            continue
        # palabra del tipo (también las que vienen después de la referencia: «estuche a15 negro»)
        tipo_n.append(palabra)
        tipo.append(CONECTORES[palabra] if palabra in CONECTORES and tipo else _bonito(palabra))
    cerrar()
    if marca and not refs:
        refs.append(" ".join(marca))         # «audífonos jbl» → sirve para / marca JBL

    agregado = None
    if tipo_n and not (set(tipo_n) & SUSTANTIVOS):
        if tipo_n[0] in IMPLICA_VIDRIO:
            agregado = "Vidrio"
        elif tipo_n[0] in IMPLICA_ESTUCHE:
            agregado = "Estuche"
    # un enlace suelto al principio o al final no es parte del tipo: «estuche para | A15» → «Estuche»
    while tipo_n and tipo_n[-1] in CONECTORES:
        tipo_n.pop(); tipo.pop()
    while tipo_n and tipo_n[0] in CONECTORES:
        tipo_n.pop(0); tipo.pop(0)
    if tipo and not agregado:
        tipo[0] = tipo[0][:1].upper() + tipo[0][1:]
    if not tipo_n and refs:
        tipo_txt = ""
    else:
        tipo_txt = " ".join(([agregado] if agregado else []) + tipo)

    # coincidir con lo que ya existe en el inventario (se respeta cómo está escrito allí)
    clave = lambda s: " ".join(w for w in _n(s).split() if w not in CONECTORES)
    for t in tipos_conocidos:
        if tipo_txt and clave(t) == clave(tipo_txt):
            tipo_txt = t
            break
    conocidas = {clave(r): r for r in refs_conocidas}
    marcas_n = {_n(v) for v in MARCAS.values()}

    def con_conocida(r):
        """«Samsung A12» → «A12» si en el inventario la referencia está escrita sin la marca."""
        if clave(r) in conocidas:
            return conocidas[clave(r)]
        palabras = r.split()
        while len(palabras) > 1 and _n(palabras[0]) in marcas_n:
            palabras = palabras[1:]
            resto = " ".join(palabras)
            if re.search(r"[a-z]", _n(resto)) and re.search(r"\d", resto) and clave(resto) in conocidas:
                return conocidas[clave(resto)]
        return r
    refs = [con_conocida(r) for r in refs]
    vistos, unicas = set(), []
    for r in refs:
        if clave(r) not in vistos:
            vistos.add(clave(r)); unicas.append(r)
    refs = unicas

    nombre = " ".join(x for x in [tipo_txt, " / ".join(refs)] if x)
    return {"original": original, "nombre": nombre, "tipo": tipo_txt, "refs": refs,
            "correcciones": correcciones, "agregado": agregado}


def formatear_ref(texto: str, refs_conocidas=()) -> str:
    """Una referencia escrita a mano («y9 2019», «iphone 15 pro max»): se respeta entera, solo se arregla
    cómo se escribe cada palabra. Si ya existe en el inventario se usa como está escrita allí."""
    clave = lambda x: " ".join(_n(x).split())
    for r in refs_conocidas:
        if clave(r) == clave(texto):
            return r
    partes = []
    for f in _preparar(texto):
        if f == "/":
            continue
        if any(c.isdigit() for c in f):
            partes.append(f.upper())
        else:
            partes.append(_bonito(_palabra(f)[0]))
    return " ".join(partes) or " ".join(str(texto).split())
