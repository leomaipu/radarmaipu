"""Buscador de giros en lenguaje natural: "vendo completos y churrascos" -> Fuente de soda.

Solo sugiere giros; nunca decide si un negocio se puede instalar (eso lo hace el motor de reglas) y el vecino
confirma la sugerencia. Combina dos señales:

- léxica: qué parte de la consulta aparece en las frases del giro (raíces Snowball, sin tildes, ponderadas por
  lo informativa que es cada palabra). No depende de nada externo.
- semántica (opcional): similitud de embeddings entre la consulta y cada frase del giro, calculada por un
  `Embebedor` (puerto). En producción lo implementa Ollama (nucleo/ollama.py); en pruebas, un doble.

Las frases de cada giro salen de giros.json (nombre, sinónimos, palabras de actividad) y de los ejemplos de
buscador_giros.json. Los umbrales y pesos están en buscador_giros.json.
"""
from __future__ import annotations

import math
import numbers
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
import logging
from typing import Protocol, Sequence

import snowballstemmer

log = logging.getLogger(__name__)

_STEMMER = snowballstemmer.stemmer("spanish")
_PALABRA = re.compile(r"[a-z0-9ñ]+")


class Embebedor(Protocol):
    """Puerto: convierte textos en vectores. Lanza EmbeddingsNoDisponibles si el servicio no responde.
    `indexacion=True` marca los lotes del índice (pueden tardar más que una consulta)."""

    modelo: str

    def embeber(self, textos: Sequence[str], *, indexacion: bool = False) -> list[list[float]]: ...


class EmbeddingsNoDisponibles(RuntimeError):
    """El servicio de embeddings no respondió o respondió algo inválido."""


@dataclass(frozen=True)
class Sugerencia:
    codigo: str
    nombre: str
    puntaje: float
    lexico: float
    semantico: float | None
    frase: str  # frase del giro que más se parece a la consulta


@dataclass
class Resultado:
    modo: str  # "semantico" | "lexico"
    sugerencias: list[Sugerencia] = field(default_factory=list)


def sin_tildes(texto: str) -> str:
    base = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in base if unicodedata.category(c) != "Mn" or c == "̃").replace("ñ", "ñ")


def raices(texto: str, vacias: frozenset[str]) -> list[str]:
    palabras = [p for p in _PALABRA.findall(sin_tildes(texto)) if p not in vacias]
    return _STEMMER.stemWords(palabras)


def frases_por_giro(giros: dict, cfg_b: dict) -> dict[str, list[str]]:
    """Frases que describen cada giro, sin repetir (sin importar mayúsculas)."""
    ejemplos = cfg_b.get("ejemplos", {})
    salida = {}
    for codigo, g in giros.items():
        actividad = [p.strip().lower() for p in g.get("palabras_actividad") or []]
        candidatas = [g["nombre"], *(g.get("sinonimos") or []), *actividad, *ejemplos.get(codigo, [])]
        vistas, frases = set(), []
        for f in candidatas:
            clave = sin_tildes(f).strip()
            if clave and clave not in vistas:
                vistas.add(clave)
                frases.append(f)
        salida[codigo] = frases
    return salida


def _coseno(a: Sequence[float], b: Sequence[float]) -> float:
    num = sum(x * y for x, y in zip(a, b))
    den = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return num / den if den else 0.0


class IndiceLexico:
    """Cobertura ponderada por IDF de las raíces de la consulta en la bolsa de raíces de cada giro.

    `vocabulario`: palabras que el catastro de patentes asocia a cada giro (raíz -> palabra), con menos peso que
    las frases propias del giro (`peso_catastro`). Ver nucleo/vocabulario_catastro.py."""

    def __init__(self, frases: dict[str, list[str]], cfg_lex: dict, vacias: frozenset[str],
                 vocabulario: dict[str, dict[str, str]] | None = None):
        self.cfg, self.vacias = cfg_lex, vacias
        self.bolsas = {c: {r for f in fs for r in raices(f, vacias)} for c, fs in frases.items()}
        self.vocabulario = {c: v for c, v in (vocabulario or {}).items() if c in self.bolsas}
        n = len(self.bolsas)
        df: dict[str, int] = {}
        for c, bolsa in self.bolsas.items():
            for r in bolsa | set(self.vocabulario.get(c, {})):
                df[r] = df.get(r, 0) + 1
        self.idf = {r: math.log(1 + n / d) for r, d in df.items()}
        self.idf_desconocida = math.log(1 + n)  # una palabra que ningún giro usa pesa como la más rara

    def _coincidencia(self, r: str, bolsa: set[str], vocab: dict[str, str] | None = None) -> float:
        if r in bolsa:
            return 1.0
        largo = self.cfg["largo_minimo_prefijo"]
        if len(r) >= largo and any(b.startswith(r) or (len(b) >= largo and r.startswith(b)) for b in bolsa):
            return self.cfg["peso_prefijo"]
        if vocab and r in vocab:
            return self.cfg["peso_catastro"]
        return 0.0

    def puntajes(self, consulta: str) -> dict[str, float]:
        rs = list(dict.fromkeys(raices(consulta, self.vacias)))
        if not rs:
            return {}
        pesos = {r: self.idf.get(r, self.idf_desconocida) for r in rs}
        total = sum(pesos.values())
        return {c: sum(pesos[r] * self._coincidencia(r, b, self.vocabulario.get(c)) for r in rs) / total
                for c, b in self.bolsas.items()}


class IndiceSemantico:
    """Vectores de las frases de cada giro, calculados una vez por modelo y reutilizados entre consultas."""

    def __init__(self, frases: dict[str, list[str]], embebedor: Embebedor, cfg_sem: dict):
        self.frases, self.cfg = frases, cfg_sem
        pref = cfg_sem.get("prefijo_documento", "")
        planas = [(c, f) for c, fs in frases.items() for f in fs]
        textos = [pref + f for _, f in planas]
        lote = cfg_sem["tamano_lote"]
        vectores = [v for i in range(0, len(textos), lote)
                    for v in embebedor.embeber(textos[i:i + lote], indexacion=True)]
        if len(vectores) != len(planas):
            raise EmbeddingsNoDisponibles("El servicio devolvió una cantidad distinta de vectores")
        self.dimension = len(vectores[0]) if vectores else 0
        if any(len(v) != self.dimension or not all(isinstance(x, numbers.Real) for x in v) for v in vectores):
            raise EmbeddingsNoDisponibles("Vectores con dimensión distinta o valores no numéricos")
        self.vectores: dict[str, list[tuple[str, list[float]]]] = {}
        for (c, f), v in zip(planas, vectores):
            self.vectores.setdefault(c, []).append((f, v))

    def puntajes(self, vector_consulta: Sequence[float]) -> dict[str, tuple[float, str]]:
        if len(vector_consulta) != self.dimension or not all(isinstance(x, numbers.Real) for x in vector_consulta):
            raise EmbeddingsNoDisponibles("Vector de consulta inválido")
        salida = {}
        for c, pares in self.vectores.items():
            sim, frase = max(((_coseno(vector_consulta, v), f) for f, v in pares), key=lambda x: x[0])
            salida[c] = (sim, frase)
        return salida


class BuscadorGiros:
    """Fachada del buscador.

    El índice semántico se arma en un hilo aparte (nunca dentro de la consulta de un vecino): mientras no está
    listo, o si falló hace menos de `pausa_tras_falla_s`, el buscador responde en modo léxico.
    """

    def __init__(self, giros: dict, cfg_b: dict, embebedor: Embebedor | None = None,
                 reloj=time.monotonic, vocabulario: dict[str, dict[str, str]] | None = None):
        self.giros, self.cfg = giros, cfg_b
        self.vacias = frozenset(sin_tildes(p) for p in cfg_b["palabras_vacias"])
        self.frases = frases_por_giro(giros, cfg_b)
        self.lexico = IndiceLexico(self.frases, cfg_b["lexico"], self.vacias, vocabulario)
        self.embebedor = embebedor
        self._semantico: IndiceSemantico | None = None
        self._hilo: threading.Thread | None = None
        self._fallo_en: float | None = None
        self._reloj = reloj
        self._candado = threading.Lock()

    def _armar_indice(self) -> None:
        try:
            indice = IndiceSemantico(self.frases, self.embebedor, self.cfg["semantico"])
        except Exception as e:  # cualquier falla deja registro y pausa: nunca un hilo nuevo por cada tecla
            log.warning("No se pudo armar el índice semántico de giros (%s): modo léxico", type(e).__name__)
            with self._candado:
                self._fallo_en = self._reloj()
            return
        with self._candado:
            self._semantico, self._fallo_en = indice, None

    def preparar(self, esperar: bool = False) -> bool:
        """Lanza la construcción del índice si hace falta. Con `esperar`, bloquea hasta terminar (comandos, pruebas).
        Devuelve si el índice semántico quedó listo."""
        if self.embebedor is None:
            return False
        with self._candado:
            if self._semantico is not None:
                return True
            reciente = self._fallo_en is not None and self._reloj() - self._fallo_en < self.cfg["semantico"]["pausa_tras_falla_s"]
            if (self._hilo is None or not self._hilo.is_alive()) and not (reciente and not esperar):
                self._hilo = threading.Thread(target=self._armar_indice, name="indice-giros", daemon=True)
                self._hilo.start()
            hilo = self._hilo
        if esperar and hilo is not None:
            hilo.join()
        return self._semantico is not None

    def consulta_valida(self, consulta: str) -> str | None:
        texto = " ".join((consulta or "").split())[: self.cfg["max_caracteres"]]
        return texto if len(texto) >= self.cfg["min_caracteres"] else None

    def _mejor_frase_lexica(self, codigo: str, consulta: str) -> str:
        """Frase del giro que más palabras comparte con la consulta (también por prefijo); vacía si ninguna."""
        rs = list(dict.fromkeys(raices(consulta, self.vacias)))
        mejor, puntaje = "", 0.0
        for f in self.frases[codigo]:
            bolsa = set(raices(f, self.vacias))
            p = sum(self.lexico._coincidencia(r, bolsa) for r in rs)
            if p > puntaje:
                mejor, puntaje = f, p
        if not mejor:  # solo calzó por el vocabulario del catastro: se muestra esa palabra
            vocab = self.lexico.vocabulario.get(codigo, {})
            mejor = next((vocab[r] for r in rs if r in vocab), "")
        return mejor

    def buscar(self, consulta: str) -> Resultado:
        """Sugerencias ordenadas. Sin índice semántico listo, o si el embebedor falla, responde en modo léxico."""
        texto = self.consulta_valida(consulta)
        if texto is None:
            return Resultado(modo="lexico")
        lex = self.lexico.puntajes(texto)
        sem = None
        if self.preparar():
            try:
                [vq] = self.embebedor.embeber([self.cfg["semantico"].get("prefijo_consulta", "") + texto])
                sem = self._semantico.puntajes(vq)
            except (EmbeddingsNoDisponibles, ValueError, TypeError):
                sem = None
        if sem is not None:
            cs = self.cfg["semantico"]
            filas = [(c, cs["peso_semantico"] * s + cs["peso_lexico"] * lex.get(c, 0.0), lex.get(c, 0.0), s, f)
                     for c, (s, f) in sem.items()]
            umbral, modo = cs["umbral_minimo"], "semantico"
        else:
            filas = [(c, p, p, None, "") for c, p in lex.items()]
            umbral, modo = self.cfg["lexico"]["umbral_minimo"], "lexico"
        filas = sorted((f for f in filas if f[1] >= umbral), key=lambda f: (-f[1], self.giros[f[0]]["nombre"]))
        sugerencias = [
            Sugerencia(codigo=c, nombre=self.giros[c]["nombre"], puntaje=round(p, 4), lexico=round(lx, 4),
                       semantico=None if s is None else round(s, 4),
                       frase=f or self._mejor_frase_lexica(c, texto))
            for c, p, lx, s, f in filas[: self.cfg["max_sugerencias"]]
        ]
        return Resultado(modo=modo, sugerencias=sugerencias)
