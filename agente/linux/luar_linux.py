#!/usr/bin/env python3
"""
LuAr para Linux (Ubuntu Server), 19/11/2026. Mesmo agente do Windows (agent_core.py + internet_speed.py),
rodando como serviço systemd "luar" (criado pelo instalar.sh). Pastas:
    /opt/luar/app   código (este arquivo, agent_core.py, internet_speed.py)
    /opt/luar/lib   bibliotecas Python que vão junto no pacote (psutil, pg8000, requests, python-dotenv)
    /opt/luar/.env  conexão com o banco (chmod 600)   /opt/luar/unidade.json   unidade escolhida
    /var/log/luar/agent.log

Uso (como root):
    luar_linux.py --run                 modo contínuo (é o que o systemd executa)
    luar_linux.py --testar-banco        conecta no banco e cadastra/atualiza esta máquina
    luar_linux.py --coletar             mostra a coleta de hardware (não grava no banco)
    luar_linux.py --listar-unidades     lista as unidades
    luar_linux.py --unidade N           grava a unidade desta máquina
    luar_linux.py --diagnostico-rede    testa as fontes de download/upload (igual ao Windows)
    luar_linux.py --version
"""
import argparse
import json
import os
import signal
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(AQUI), "lib")
for p in (AQUI, LIB):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

import agent_core as ac  # noqa: E402


def _sigterm(signum, frame):
    # systemctl stop / restart: encerra os workers como no Ctrl+C
    raise KeyboardInterrupt


def testar_banco():
    unidade = ac.read_unidade_config()
    if unidade is None:
        print("ERRO: unidade não escolhida (use --unidade N).")
        return 1
    try:
        conn = ac.get_db_connection()
    except Exception as e:
        print(f"ERRO: não conectou no banco {ac.DB_HOST}:{ac.DB_PORT} ({e}).")
        print("Confira o .env, a rede até o servidor e se a porta está liberada no firewall.")
        return 1
    try:
        mid = ac.upsert_maquina(conn, ac.get_hostname(), unidade_id=unidade)
        print(f"OK: banco {ac.DB_HOST}:{ac.DB_PORT}, máquina '{ac.get_hostname()}' id={mid}, "
              f"unidade {unidade} - {ac.UNIDADES_MAP.get(unidade, '?')}")
        return 0
    except Exception as e:
        print(f"ERRO ao cadastrar a máquina: {e}")
        print("Se o erro fala em chave estrangeira (foreign key), a unidade não existe no banco.")
        return 1
    finally:
        try:
            conn.close()
        except Exception:
            pass


def coletar():
    hw = ac._collect_hardware_full()
    resumo = {
        "sistema": " ".join(x for x in ((hw.get("os") or {}).get("system"), (hw.get("os") or {}).get("release")) if x),
        "processador": (hw.get("cpu") or {}).get("model"),
        "cpu_%": (hw.get("cpu") or {}).get("percent"),
        "ram": hw.get("memory"),
        "discos": hw.get("disks"),
        "disco_io_%": (hw.get("disk_io") or {}).get("busy_percent"),
    }
    print(json.dumps(resumo, ensure_ascii=False, indent=2, default=str))
    return 0 if hw else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="LuAr - agente para Linux")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--run", action="store_true")
    g.add_argument("--testar-banco", action="store_true")
    g.add_argument("--coletar", action="store_true")
    g.add_argument("--listar-unidades", action="store_true")
    g.add_argument("--unidade", type=int)
    g.add_argument("--diagnostico-rede", action="store_true")
    g.add_argument("--version", action="store_true")
    a = ap.parse_args(argv)

    if a.version:
        print(f"LuAr {ac.AGENT_VERSION} (Linux)")
        return 0
    if a.listar_unidades:
        for k, v in sorted(ac.UNIDADES_MAP.items()):
            print(f"{k:>3} - {v}")
        return 0
    if a.unidade is not None:
        if a.unidade not in ac.UNIDADES_MAP:
            print(f"ERRO: unidade {a.unidade} não existe. Use --listar-unidades.")
            return 1
        if not ac.write_unidade_config(a.unidade):
            print(f"ERRO: não gravou {ac.UNIDADE_CONFIG_PATH} (rode como root).")
            return 1
        print(f"Unidade gravada: {a.unidade} - {ac.UNIDADES_MAP[a.unidade]}")
        return 0
    if a.testar_banco:
        return testar_banco()
    if a.coletar:
        return coletar()
    if a.diagnostico_rede:
        return ac.diagnostico_rede()
    signal.signal(signal.SIGTERM, _sigterm)
    ac.main_loop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
