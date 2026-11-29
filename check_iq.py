import numpy as np

raw = np.fromfile("gps_l1.bin", dtype=np.uint8).astype(np.float32) - 127.5
iq = raw[0::2] + 1j * raw[1::2]

print("samples:", len(iq))
print("mean:", np.mean(iq))
print("std I/Q:", np.std(iq.real), np.std(iq.imag))
print("clip ratio:", np.mean((raw <= -127) | (raw >= 127)))

