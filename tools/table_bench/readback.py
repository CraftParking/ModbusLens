"""Independent check: read holding registers straight off a simulated device."""
import sys
from pymodbus.client import ModbusTcpClient
port, unit, off = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
c = ModbusTcpClient("127.0.0.1", port=port); c.connect()
r = c.read_holding_registers(off, count=1, device_id=unit)
print(r.registers[0] if not r.isError() else f"ERR {r}")
c.close()
