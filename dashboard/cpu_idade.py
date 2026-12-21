"""
Ano aproximado de lançamento do processador, a partir do texto de `monitoramento_hardware.modelo_cpu`.

Usado pela etiqueta "CPU antiga" do painel (processador lançado antes de 2021 = máquina que precisa de atenção).
Regra prática (19/11/2026):
  * Intel Core: até a 10ª geração é antiga; 11ª geração em diante, não (a 11ª mobile saiu no fim de 2020,
    mas já é a arquitetura nova). Core 2, Pentium 4, Atom e Xeon E3/E5/E7 também são antigas.
  * Pentium/Celeron: pelas séries conhecidas (G1xxx..G6xxx, J/N até N4120, 1xxx..6xxx) = antigas.
  * AMD Ryzen: séries 1000 a 4000 são antigas; 5000 em diante, não. A-series, FX, Phenom, Athlon (exceto 7xxx),
    Sempron e E1/E2 são antigas.
  * Texto que não se encaixa em nenhuma regra: sem etiqueta (ano desconhecido = None).
Sem dependências: testado em tests/test_dashboard_ui.py.
"""
import re

ANO_CORTE = 2021

# geração Intel Core -> ano aproximado de lançamento
_ANO_GERACAO_INTEL = {1: 2010, 2: 2011, 3: 2012, 4: 2013, 5: 2015, 6: 2015, 7: 2017, 8: 2017, 9: 2018,
                      10: 2019, 11: 2021, 12: 2021, 13: 2022, 14: 2023, 15: 2024}
# série Ryzen (primeiro dígito do número do modelo) -> ano aproximado
_ANO_SERIE_RYZEN = {1: 2017, 2: 2018, 3: 2019, 4: 2020, 5: 2021, 6: 2022, 7: 2023, 8: 2024, 9: 2024}


def _texto(modelo):
    s = str(modelo or "")
    s = re.sub(r"\((?:R|TM|tm|r)\)|[®™]", " ", s)
    return " ".join(s.split())


def _geracao_intel_core(s):
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\s+Gen\b", s, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"\bCore\s+i[3579]\s*[- ]\s*(\d{3,5})([A-Z]{0,2}\d?)\b", s, re.I)
    if not m:
        m = re.search(r"\bi[3579]\s*-\s*(\d{3,5})([A-Z]{0,2}\d?)\b", s, re.I)
    if not m:
        # 1ª geração: "Core i5 CPU 650"
        if re.search(r"\bCore\s+i[3579]\s+CPU\s+\d{3}\b", s, re.I):
            return 1
        return None
    num, suf = m.group(1), (m.group(2) or "").upper()
    if len(num) == 3:
        return 1
    if len(num) == 5:
        return int(num[:2])
    # 4 dígitos: "8400" = 8ª; "1135G7"/"1035G1"/"1235U" = 10ª..14ª mobile
    if num[0] == "1" and num[1] in "01234" and (suf.startswith("G") or suf[:1] in ("U", "P", "H", "Y")):
        return int(num[:2])
    if num[0] == "1":
        return None
    return int(num[0])


def _ano_pentium_celeron(s):
    m = re.search(r"\b(?:Pentium|Celeron)(?:\s+(?:Gold|Silver|Dual[- ]Core))?\s*(?:CPU\s+)?([GJN])?\s*(\d{3,4})([A-Z]{0,2})\b",
                  s, re.I)
    if not m:
        if re.search(r"\bPentium\s*(?:4|D|III|II|M)\b", s, re.I):
            return 2005
        return None
    letra, num = (m.group(1) or "").upper(), m.group(2)
    n = int(num)
    if letra == "G":
        # G1xxx 2012, G2xxx 2013, G3xxx 2014, G4xxx 2016, G5xxx 2018, G6xxx 2020, G7xxx 2022
        return {1: 2012, 2: 2013, 3: 2014, 4: 2016, 5: 2018, 6: 2020}.get(n // 1000, 2022 if n >= 7000 else 2011)
    if letra in ("J", "N"):
        if n <= 4120:
            return 2016
        return 2021
    if len(num) == 4:
        # Celeron/Pentium móveis sem letra: 1xxx..6xxx (2013-2020); 7xxx em diante (2022+)
        return 2018 if int(num[0]) <= 6 else 2022
    return 2010


def ano_cpu(modelo):
    """Ano aproximado de lançamento ou None se não for possível dizer."""
    s = _texto(modelo)
    if not s:
        return None
    if re.search(r"\bCore\s+Ultra\b", s, re.I):
        return 2023
    if re.search(r"\bCore\s*2\b|\bCore\s+(?:Duo|Solo)\b|\bAtom\b", s, re.I):
        return 2008
    if re.search(r"\bIntel\b", s, re.I) and re.search(r"\bN(?:50|95|97|100|200|300|305)\b", s):
        return 2023  # Intel N100/N200/N95... (Alder Lake-N)
    g = _geracao_intel_core(s)
    if g is not None:
        return _ANO_GERACAO_INTEL.get(g, 2024 if g > 15 else None)
    if re.search(r"\bPentium|\bCeleron", s, re.I):
        return _ano_pentium_celeron(s)
    if re.search(r"\bXeon\b", s, re.I):
        if re.search(r"\b(?:E[357]|L|X|W)\d?-?\s*\d{4}", s) and not re.search(r"\bE-2[3-9]\d\d|\bW-[13]\d\d\d", s):
            return 2014
        return None
    m = re.search(r"\bRyzen\s+(?:Threadripper\s+(?:PRO\s+)?)?(?:\d\s+(?:PRO\s+)?)?(\d)\d{3}", s, re.I)
    if m:
        return _ANO_SERIE_RYZEN.get(int(m.group(1)))
    if re.search(r"\bRyzen\s+AI\b", s, re.I):
        return 2024
    m = re.search(r"\bAthlon\b(?:\s+(?:Gold|Silver|PRO))?\s*(\d)?", s, re.I)
    if m:
        return 2022 if m.group(1) == "7" else 2018
    if re.search(r"\bAMD\b.*\b(?:A(?:4|6|8|9|10|12)[- ]\d|FX|Phenom|Sempron|Turion|E[12][- ]\d)", s, re.I):
        return 2014
    return None


def cpu_antiga(modelo):
    ano = ano_cpu(modelo)
    return ano is not None and ano < ANO_CORTE
