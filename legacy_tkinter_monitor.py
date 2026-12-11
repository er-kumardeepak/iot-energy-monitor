import tkinter as tk
import serial
import sys

SERIAL_PORT = '/dev/ttyS0'
BAUD_RATE = 115200

try:
    ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)
except serial.SerialException as e:
    print(f"Error opening serial port: {e}")
    sys.exit(1)

def update_data():
    try:
        if ser.in_waiting > 0:
            line = ser.readline().decode('utf-8', errors='ignore').strip()
            
            # Expected format: 10 EM2M values | 13 EM4M values
            if line.startswith("DATA:"):
                data_str = line.replace("DATA:", "")
                parts = data_str.split('|')
                
                if len(parts) == 2:
                    em2m_vals = parts[0].split(',')
                    em4m_vals = parts[1].split(',')
                    
                    # Verify we received exactly 10 and 13 values
                    if len(em2m_vals) == 10 and len(em4m_vals) == 13:
                        # Update EM2M (10 values)
                        lbl_v2.config(text=f"{em2m_vals[0]} V")
                        lbl_i2.config(text=f"{em2m_vals[1]} A")
                        lbl_pf2.config(text=f"{em2m_vals[2]}")
                        lbl_hz2.config(text=f"{em2m_vals[3]} Hz")
                        lbl_kw2.config(text=f"{em2m_vals[4]} kW")
                        lbl_kvar2.config(text=f"{em2m_vals[5]} kVAr")
                        lbl_kva2.config(text=f"{em2m_vals[6]} kVA")
                        lbl_kwh2.config(text=f"{em2m_vals[7]} kWh")
                        lbl_kvarh2.config(text=f"{em2m_vals[8]} kVArh")
                        lbl_kvah2.config(text=f"{em2m_vals[9]} kVAh")
                        
                        # Update EM4M (13 values)
                        lbl_v4_1.config(text=f"{em4m_vals[0]} V")
                        lbl_v4_2.config(text=f"{em4m_vals[1]} V")
                        lbl_v4_3.config(text=f"{em4m_vals[2]} V")
                        lbl_i4_1.config(text=f"{em4m_vals[3]} A")
                        lbl_i4_2.config(text=f"{em4m_vals[4]} A")
                        lbl_i4_3.config(text=f"{em4m_vals[5]} A")
                        lbl_pf4.config(text=f"{em4m_vals[6]}")
                        lbl_hz4.config(text=f"{em4m_vals[7]} Hz")
                        lbl_kw4.config(text=f"{em4m_vals[8]} kW")
                        lbl_kvar4.config(text=f"{em4m_vals[9]} kVAr")
                        lbl_kva4.config(text=f"{em4m_vals[10]} kVA")
                        lbl_kwh4.config(text=f"{em4m_vals[11]} kWh")
                        lbl_kvarh4.config(text=f"{em4m_vals[12]} kVArh")
                        
                lbl_raw.config(text=f"Raw RX: {line}")
    except Exception as e:
        lbl_raw.config(text=f"Parse Error: {e}")

    root.after(100, update_data)

# --- GUI Setup ---
root = tk.Tk()
root.title("Advanced Modbus Energy Monitor")
root.geometry("1024x600") # Larger window to fit all new rows
root.configure(bg="#1e1e2e")

# Press Escape to close the window easily
root.bind('<Escape>', lambda e: root.destroy())

tk.Label(root, text="Comprehensive Energy Dashboard", font=("Helvetica", 20, "bold"), bg="#1e1e2e", fg="#cdd6f4").pack(pady=5)

frame = tk.Frame(root, bg="#1e1e2e")
frame.pack(expand=True, fill="both", padx=10)

# --- Helper function to draw columns ---
def create_column(parent, title, params):
    col = tk.Frame(parent, bg="#313244", bd=2, relief="ridge")
    tk.Label(col, text=title, font=("Helvetica", 16, "bold"), bg="#313244", fg="#89b4fa").grid(row=0, column=0, columnspan=2, pady=5)
    
    labels = {}
    for i, p in enumerate(params):
        tk.Label(col, text=p, font=("Helvetica", 12), bg="#313244", fg="#bac2de").grid(row=i+1, column=0, sticky="e", padx=10, pady=1)
        val_lbl = tk.Label(col, text="--", font=("Helvetica", 12, "bold"), bg="#313244", fg="#a6e3a1")
        val_lbl.grid(row=i+1, column=1, sticky="w", padx=10, pady=1)
        labels[p] = val_lbl
    return col, labels

# --- Draw EM2M Column ---
em2m_params = ["Voltage (L-N)", "Current", "Power Factor", "Frequency", "Active Pwr (kW)", "Reactive Pwr (kVAr)", "Apparent Pwr (kVA)", "Active Energy (kWh)", "Reactive Energy (kVArh)", "Apparent Energy (kVAh)"]
frame_em2m, em2m_lbls = create_column(frame, "EM2M (Single-Phase)", em2m_params)
frame_em2m.pack(side="left", expand=True, fill="both", padx=10, pady=5)

lbl_v2, lbl_i2, lbl_pf2, lbl_hz2 = em2m_lbls["Voltage (L-N)"], em2m_lbls["Current"], em2m_lbls["Power Factor"], em2m_lbls["Frequency"]
lbl_kw2, lbl_kvar2, lbl_kva2 = em2m_lbls["Active Pwr (kW)"], em2m_lbls["Reactive Pwr (kVAr)"], em2m_lbls["Apparent Pwr (kVA)"]
lbl_kwh2, lbl_kvarh2, lbl_kvah2 = em2m_lbls["Active Energy (kWh)"], em2m_lbls["Reactive Energy (kVArh)"], em2m_lbls["Apparent Energy (kVAh)"]

# --- Draw EM4M Column ---
em4m_params = ["Voltage V1 (L-N)", "Voltage V2 (L-N)", "Voltage V3 (L-N)", "Current I1", "Current I2", "Current I3", "Power Factor", "Frequency", "Total Active Pwr (kW)", "Total Reactive Pwr (kVAr)", "Total Apparent Pwr (kVA)", "Total Active Energy (kWh)", "Total Reactive Energy (kVArh)"]
frame_em4m, em4m_lbls = create_column(frame, "EM4M (Three-Phase)", em4m_params)
frame_em4m.pack(side="right", expand=True, fill="both", padx=10, pady=5)

lbl_v4_1, lbl_v4_2, lbl_v4_3 = em4m_lbls["Voltage V1 (L-N)"], em4m_lbls["Voltage V2 (L-N)"], em4m_lbls["Voltage V3 (L-N)"]
lbl_i4_1, lbl_i4_2, lbl_i4_3 = em4m_lbls["Current I1"], em4m_lbls["Current I2"], em4m_lbls["Current I3"]
lbl_pf4, lbl_hz4 = em4m_lbls["Power Factor"], em4m_lbls["Frequency"]
lbl_kw4, lbl_kvar4, lbl_kva4 = em4m_lbls["Total Active Pwr (kW)"], em4m_lbls["Total Reactive Pwr (kVAr)"], em4m_lbls["Total Apparent Pwr (kVA)"]
lbl_kwh4, lbl_kvarh4 = em4m_lbls["Total Active Energy (kWh)"], em4m_lbls["Total Reactive Energy (kVArh)"]

lbl_raw = tk.Label(root, text="Waiting for UART data...", font=("Courier", 9), bg="#1e1e2e", fg="#a6adc8")
lbl_raw.pack(side="bottom", pady=5)

root.after(100, update_data)
root.mainloop()
