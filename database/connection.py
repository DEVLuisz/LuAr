import os

import psycopg2
from dotenv import load_dotenv

# .env da raiz do projeto, independente do diretório de onde o painel/monitor é iniciado.
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(ROOT_DIR, ".env"))
load_dotenv()  # compatibilidade: .env no diretório atual (não sobrescreve o anterior)


def get_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASS"),
        connect_timeout=10,
    )
