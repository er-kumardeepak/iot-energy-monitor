import time
import threading

try:
    import serial
    import time
except ImportError:
    serial = None

class SerialManager:
    def __init__(self, port='/dev/ttyS0', baud_rate=115200):
        self.port = port
        self.baud_rate = baud_rate
        self.ser = None
        self.running = False
        self.thread = None
        
        # State
        self.is_connected = False
        self.last_raw_line = "Waiting for hardware packet on " + str(port)
        self.status_message = f"Listening on {self.port} @ {self.baud_rate} (Waiting for hardware)"
        self.rx_count = 0
        self.error_count = 0
        self.last_update_ms = None
        
        # Latest telemetry snapshot (initialized clean until live packet arrives)
        self.latest_em2m = {
            "v": 0.0, "i": 0.0, "pf": 0.0, "hz": 0.0,
            "kw": 0.0, "kvar": 0.0, "kva": 0.0,
            "kwh": 0.0, "kvarh": 0.0, "kvah": 0.0
        }
        self.latest_em4m = {
            "v1": 0.0, "v2": 0.0, "v3": 0.0,
            "i1": 0.0, "i2": 0.0, "i3": 0.0,
            "pf": 0.0, "hz": 0.0,
            "kw": 0.0, "kvar": 0.0, "kva": 0.0,
            "kwh": 0.0, "kvarh": 0.0
        }

        # Data subscriber callback
        self.callbacks = []

    def register_callback(self, cb):
        self.callbacks.append(cb)

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        self.is_connected = False

    def update_port(self, port=None, baud_rate=None):
        changed = False
        if port and port != self.port:
            self.port = str(port)
            changed = True
        if baud_rate and int(baud_rate) != self.baud_rate:
            self.baud_rate = int(baud_rate)
            changed = True

        if changed:
            if self.ser:
                try:
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None
            self.is_connected = False
            self.status_message = f"Listening on {self.port} @ {self.baud_rate} (Waiting for hardware)"

    def _open_serial(self):
        if serial is None:
            self.status_message = "pyserial not installed"
            self.is_connected = False
            return False

        try:
            if self.ser and self.ser.is_open:
                self.ser.close()
            self.ser = serial.Serial(self.port, self.baud_rate, timeout=1.0)
            self.is_connected = True
            self.status_message = f"Connected to {self.port} @ {self.baud_rate} baud"
            return True
        except Exception as e:
            self.is_connected = False
            self.ser = None
            self.status_message = f"Waiting for {self.port} ({e})"
            return False

    def _loop(self):
        while self.running:
            if not self.is_connected or not self.ser or not self.ser.is_open:
                connected = self._open_serial()
                if not connected:
                    time.sleep(2.0)
                    continue

            try:
                if self.ser.in_waiting > 0:
                    raw = self.ser.readline()
                    line = raw.decode('utf-8', errors='ignore').strip()
                    if line:
                        self.last_raw_line = f"RX: {line}"
                        self.rx_count += 1
                        self._parse_line(line)
                else:
                    time.sleep(0.02)
            except Exception as e:
                self.error_count += 1
                self.status_message = f"Serial read error on {self.port}: {e}"
                self.is_connected = False
                try:
                    if self.ser:
                        self.ser.close()
                except Exception:
                    pass
                self.ser = None
                time.sleep(2.0)

    def _parse_line(self, line: str):
        try:
            if line.startswith("DATA:"):
                data_str = line.replace("DATA:", "")
                parts = data_str.split('|')
                
                if len(parts) == 2:
                    em2m_vals = [float(x.strip()) for x in parts[0].split(',') if x.strip()]
                    em4m_vals = [float(x.strip()) for x in parts[1].split(',') if x.strip()]
                    
                    if len(em2m_vals) == 10 and len(em4m_vals) == 13:
                        self.latest_em2m = {
                            "v": em2m_vals[0],
                            "i": em2m_vals[1],
                            "pf": em2m_vals[2],
                            "hz": em2m_vals[3],
                            "kw": em2m_vals[4],
                            "kvar": em2m_vals[5],
                            "kva": em2m_vals[6],
                            "kwh": em2m_vals[7],
                            "kvarh": em2m_vals[8],
                            "kvah": em2m_vals[9]
                        }
                        
                        self.latest_em4m = {
                            "v1": em4m_vals[0],
                            "v2": em4m_vals[1],
                            "v3": em4m_vals[2],
                            "i1": em4m_vals[3],
                            "i2": em4m_vals[4],
                            "i3": em4m_vals[5],
                            "pf": em4m_vals[6],
                            "hz": em4m_vals[7],
                            "kw": em4m_vals[8],
                            "kvar": em4m_vals[9],
                            "kva": em4m_vals[10],
                            "kwh": em4m_vals[11],
                            "kvarh": em4m_vals[12]
                        }
                        self.last_update_ms = int(time.time() * 1000)

                        for cb in self.callbacks:
                            cb(self.latest_em2m, self.latest_em4m, self.last_raw_line)
        except Exception as e:
            self.error_count += 1
            self.last_raw_line = f"Parse Error: {e} [Line: {line[:30]}]"

