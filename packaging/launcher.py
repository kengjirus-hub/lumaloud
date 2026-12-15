"""จุดเริ่มของแอปที่ build ด้วย PyInstaller (Lumaloud.app / Lumaloud.exe)"""
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from lumaloud.app import run
    run()
