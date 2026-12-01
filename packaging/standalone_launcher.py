"""จุดเริ่มของแอป Standalone ที่ build ด้วย PyInstaller (QC Suite Standalone.app / QCSuiteStandalone.exe)"""
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from qcsuite.standalone.app import run
    run()
