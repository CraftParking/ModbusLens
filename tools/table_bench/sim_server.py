"""Two fake Modbus TCP devices on localhost: Meter A (unit 5, port 5021), Meter B (unit 7, port 5022).
Holding registers start at 0 everywhere. Run: python sim_server.py"""
import asyncio, sys
from pymodbus.datastore import ModbusDeviceContext, ModbusSequentialDataBlock, ModbusServerContext
from pymodbus.server import StartAsyncTcpServer

def ctx():
    return ModbusDeviceContext(hr=ModbusSequentialDataBlock(1, [0] * 1000), co=ModbusSequentialDataBlock(1, [0] * 1000),
                               ir=ModbusSequentialDataBlock(1, [0] * 1000), di=ModbusSequentialDataBlock(1, [0] * 1000))

async def main():
    a = ModbusServerContext(devices={5: ctx()}, single=False)
    b = ModbusServerContext(devices={7: ctx()}, single=False)
    await asyncio.gather(StartAsyncTcpServer(context=a, address=("127.0.0.1", 5021)),
                         StartAsyncTcpServer(context=b, address=("127.0.0.1", 5022)))
asyncio.run(main())
