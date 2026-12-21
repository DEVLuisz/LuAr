"""
Gera agente/dist/luar-linux-<versão>.tar.gz (pode rodar no Windows).

    python agente/linux/gerar_pacote.py

O pacote leva:
    instalar.sh, desinstalar.sh, VERSAO
    app/   luar_linux.py, agent_core.py, internet_speed.py
    lib/   bibliotecas Python para Linux x86_64 (Python 3.8+), baixadas do PyPI como wheels e descompactadas:
           psutil (abi3, manylinux2014), pg8000 e dependências, requests e dependências, python-dotenv.
           psycopg2 não vai: o agente usa pg8000 quando psycopg2 não existe.
Arquivos .sh e .py saem com fim de linha LF (CRLF quebra o bash).
"""
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

AQUI = os.path.dirname(os.path.abspath(__file__))
AGENTE = os.path.dirname(AQUI)
sys.path.insert(0, AGENTE)
from internet_speed import VERSAO  # noqa: E402

# Versões que ainda aceitam Python 3.8 (Ubuntu 20.04). pg8000 1.31.3+ e python-dotenv 1.1+ exigem 3.9.
LIBS = ["psutil==7.0.0", "pg8000==1.31.2", "requests==2.32.4", "python-dotenv==1.0.1"]
PLATAFORMAS = ["manylinux2014_x86_64", "manylinux_2_17_x86_64", "any"]


def baixar_wheels(destino):
    cmd = [sys.executable, "-m", "pip", "download", "--quiet", "--only-binary=:all:", "--dest", destino,
           "--python-version", "3.8", "--implementation", "cp", "--abi", "abi3", "--abi", "none", "--abi", "cp38"]
    for p in PLATAFORMAS:
        cmd += ["--platform", p]
    subprocess.run(cmd + LIBS, check=True)
    return sorted(f for f in os.listdir(destino) if f.endswith(".whl"))


def lf(caminho):
    with open(caminho, "rb") as f:
        return f.read().replace(b"\r\n", b"\n")


def adicionar(tar, nome, dados, modo=0o644):
    info = tarfile.TarInfo(nome)
    info.size = len(dados)
    info.mode = modo
    tar.addfile(info, io.BytesIO(dados))


def main():
    base = f"luar-linux-{VERSAO}"
    saida = os.path.join(AGENTE, "dist", base + ".tar.gz")
    tmp = tempfile.mkdtemp(prefix="luar_pacote_")
    try:
        wheels = baixar_wheels(tmp)
        print("Wheels:", ", ".join(wheels))
        os.makedirs(os.path.dirname(saida), exist_ok=True)
        with tarfile.open(saida + ".tmp", "w:gz") as tar:
            adicionar(tar, f"{base}/instalar.sh", lf(os.path.join(AQUI, "instalar.sh")), 0o755)
            adicionar(tar, f"{base}/desinstalar.sh", lf(os.path.join(AQUI, "desinstalar.sh")), 0o755)
            adicionar(tar, f"{base}/VERSAO", (VERSAO + "\n").encode())
            adicionar(tar, f"{base}/app/luar_linux.py", lf(os.path.join(AQUI, "luar_linux.py")), 0o755)
            for nome in ("agent_core.py", "internet_speed.py"):
                adicionar(tar, f"{base}/app/{nome}", lf(os.path.join(AGENTE, nome)))
            n = 0
            for w in wheels:
                with zipfile.ZipFile(os.path.join(tmp, w)) as z:
                    for item in z.infolist():
                        if item.is_dir():
                            continue
                        dados = z.read(item)
                        modo = 0o755 if item.filename.endswith(".so") else 0o644
                        adicionar(tar, f"{base}/lib/{item.filename}", dados, modo)
                        n += 1
            print(f"lib/: {n} arquivos")
        os.replace(saida + ".tmp", saida)
        print("Pacote:", saida, f"({os.path.getsize(saida) / 1024:.0f} KB)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
