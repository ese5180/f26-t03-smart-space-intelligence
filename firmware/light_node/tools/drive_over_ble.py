"""Drive the S2I light node over BLE from a PC, as the gateway does: write 7-byte commands, read 3-byte ACKs.
Needs `pip install bleak` and the PC's Bluetooth on, with no gateway connected to the node.

    python drive_over_ble.py demo                       each segment, a path light, an alarm flash, bad commands
    python drive_over_ble.py off
    python drive_over_ble.py 0b1111 40 255 160 60       segments 1-4, 40 %, warm white"""
import asyncio
import struct
import sys
import time

from bleak import BleakClient, BleakScanner

UUID = "{:08x}-760d-4b95-a9c4-790ade7bd708"
SVC, COMMAND, ACK = UUID.format(0x68d51001), UUID.format(0x68d51002), UUID.format(0x68d51003)
RESULTS = {0: "OK", 1: "BAD_LENGTH", 2: "BAD_VALUE", 3: "BUSY"}


async def main(args):
    print("scanning for S2I-Light ...")
    device = await BleakScanner.find_device_by_filter(
        lambda d, ad: d.name == "S2I-Light" or SVC in [u.lower() for u in ad.service_uuids], timeout=15)
    if device is None:
        sys.exit("S2I-Light not found")
    print("found", device.address, device.name)
    acks = asyncio.Queue()
    async with BleakClient(device) as client:
        await client.start_notify(ACK, lambda _, data: acks.put_nowait((time.perf_counter(), bytes(data))))
        seq = 0

        async def send(mask, brightness, r, g, b, raw=None):
            nonlocal seq
            seq += 1
            payload = raw if raw is not None else struct.pack("<HBBBBB", seq, mask, brightness, r, g, b)
            t0 = time.perf_counter()
            await client.write_gatt_char(COMMAND, payload, response=True)
            try:
                t1, data = await asyncio.wait_for(acks.get(), 2)
                got_seq, result = struct.unpack("<HB", data)
                print(f"seq {seq:3d} mask {mask:04b} {brightness:3d}% rgb ({r},{g},{b}) -> ack seq {got_seq} "
                      f"{RESULTS.get(result, result)} in {(t1 - t0) * 1000:.0f} ms")
            except asyncio.TimeoutError:
                print(f"seq {seq} no ACK within 2 s")

        if args[0] == "demo":
            for mask, colour in ((0b0001, (255, 0, 0)), (0b0010, (0, 255, 0)), (0b0100, (0, 0, 255)), (0b1000, (255, 255, 255))):
                await send(mask, 60, *colour)
                await asyncio.sleep(0.8)
            print("path light: all four segments, warm white, 40%")
            await send(0b1111, 40, 255, 160, 60)
            await asyncio.sleep(1.5)
            print("alarm: red, on and off every 0.5 s, three times")
            for _ in range(3):
                await send(0b1111, 100, 255, 0, 0)
                await asyncio.sleep(0.5)
                await send(0, 0, 0, 0, 0)
                await asyncio.sleep(0.5)
            print("bad values must be refused")
            await send(0b10000, 50, 1, 1, 1)
            await send(1, 101, 1, 1, 1)
            await send(0, 0, 0, 0, 0, raw=b"\x63\x00\x01")
            await send(0, 0, 0, 0, 0)
        elif args[0] == "off":
            await send(0, 0, 0, 0, 0)
        else:
            await send(*(int(a, 0) for a in args[:5]))


asyncio.run(main(sys.argv[1:] or ["demo"]))
