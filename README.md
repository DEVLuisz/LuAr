# 📡 LuAr 2.0

Monitoramento de **internet** e **hardware** de todas as unidades do Grupo Ravanello, num painel só.

Um agente leve roda em cada máquina Windows (e nos servidores Ubuntu), mede a velocidade da internet de tempos em tempos e coleta CPU, memória e afins a cada poucos segundos. Tudo vai pra um PostgreSQL e aparece num painel Streamlit, onde dá pra ver na hora qual unidade está com a internet abaixo do plano ou qual máquina está no limite.

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=flat-square&logo=streamlit&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![PyInstaller](https://img.shields.io/badge/PyInstaller-1F4E79?style=flat-square&logo=python&logoColor=white)
![Parquet](https://img.shields.io/badge/Parquet-50ABF1?style=flat-square&logo=apache&logoColor=white)

## O que tem aqui

| Pasta | O que é |
|---|---|
| `agente/` | O agente. Mede a velocidade via Cloudflare (com servidores reserva), coleta o hardware e grava no banco. Vira um `LuAr.exe` com instalador próprio. |
| `agente/linux/` | Versão pros servidores Ubuntu (roda como serviço do systemd). |
| `dashboard/` | Painel Streamlit: visão geral por unidade, hardware por máquina e análise histórica. |
| `database/` | Conexão, consultas do painel, `schema.sql` e o arquivamento semanal. |

## Destaques

- **Instalador do agente com interface própria:** cria a tarefa agendada, para a versão antiga antes de atualizar e se desinstala limpo.
- **Medição espalhada no tempo:** cada máquina testa num momento diferente, pra não derrubar o link da unidade.
- **Histórico de até 1 ano sem inchar o banco:** o banco guarda só 7 dias. Toda semana os dias mais antigos vão pra arquivos **Parquet** (cópia completa + resumo por hora) e só são apagados depois de conferir o número de linhas.
- **Plano contratado x medido** por unidade, além de detecção de DDR5, idade da CPU e outros detalhes de hardware.
- Sem senha no código: tudo vem do `.env`.

## Como rodar

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env          # preencha o banco
.venv\Scripts\streamlit run dashboard/app.py --server.port 8501
```

Estrutura do banco: `database/schema.sql`.

### Agente

```bash
cd agente
python -m pip install -r requirements.txt
build_luar.bat                  # gera agente\dist\LuAr.exe
```

Pra testar sem instalar: `python agent_db.py --run-once`.

### Arquivamento

```bash
.venv\Scripts\python.exe -m database.arquivar_dados            # simulação
.venv\Scripts\python.exe -m database.arquivar_dados --apply    # arquiva e apaga
```

---

Feito por [Luís Felipe](https://github.com/DEVLuisz).
