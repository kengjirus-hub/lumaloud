"""จุดเริ่มของแอปที่ build ด้วย PyInstaller (QC Suite.app / QCSuite.exe)"""
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from qcsuite.desktop.app import run
    run()
