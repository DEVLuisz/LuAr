"""
Perfis que podem editar os setores das máquinas no painel.

Lido de LUAR_ADMIN_TIPOS (lista separada por vírgula, sem diferença de maiúsculas).
Padrão: "admin". Tipos do banco (CHECK tipo IN ('admin','gerente')):
  - admin   = TI (usuário "Suporte"): vê tudo e edita os setores;
  - gerente = visualização (usuário "Marcelo", sem unidade): vê todas as unidades, não edita.
Sem dependências externas, para ser usado também por scripts.
"""
import os

PADRAO = "admin"


def admin_tipos() -> set:
    bruto = os.getenv("LUAR_ADMIN_TIPOS", PADRAO)
    return {t.strip().lower() for t in bruto.split(",") if t.strip()}


def eh_admin(tipo) -> bool:
    return str(tipo or "").strip().lower() in admin_tipos()
