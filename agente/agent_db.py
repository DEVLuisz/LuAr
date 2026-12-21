import multiprocessing

from agent_core import main

if __name__ == "__main__":
    # Necessário em .exe do PyInstaller: impede que um processo filho relance o agente inteiro.
    multiprocessing.freeze_support()
    main()
