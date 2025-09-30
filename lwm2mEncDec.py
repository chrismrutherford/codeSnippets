#!/usr/bin/env python3
"""
LWM2M TLV message encoder/decoder
A debugging tool for LWM2M Type-Length-Value format messages.
Can decode TLV byte streams and encode structured data into TLV.
"""

import sys
import argparse
import struct
import json
from datetime import datetime

# --- TLV and LWM2M Constants (from Wakaama specification) ---

# TLV Type field bits (bits 7-6)
TLV_TYPE_OBJECT_INSTANCE = 0x00
TLV_TYPE_RESOURCE_INSTANCE = 0x40
TLV_TYPE_MULTIPLE_RESOURCE = 0x80
TLV_TYPE_RESOURCE = 0xC0
TLV_TYPE_OBJECT = 0x10

# Masks for parsing the first header byte
TLV_TYPE_MASK = 0xC0
TLV_ID_LENGTH_MASK = 0x20  # Bit 5: 0=8-bit ID, 1=16-bit ID
TLV_LENGTH_TYPE_MASK = 0x18 # Bits 4-3: Length field format
TLV_LENGTH_BITS_MASK = 0x07 # Bits 2-0: Length value (if no length field)

# LWM2M data types (for internal representation)
LWM2M_TYPE_UNDEFINED = 0
LWM2M_TYPE_OBJECT = 1
LWM2M_TYPE_OBJECT_INSTANCE = 2
LWM2M_TYPE_MULTIPLE_RESOURCE = 3
LWM2M_TYPE_STRING = 4
LWM2M_TYPE_INTEGER = 5
LWM2M_TYPE_UNSIGNED_INTEGER = 6
LWM2M_TYPE_FLOAT = 7
LWM2M_TYPE_BOOLEAN = 8
LWM2M_TYPE_OPAQUE = 9
LWM2M_TYPE_OBJECT_LINK = 10
LWM2M_TYPE_CORE_LINK = 11

# --- LWM2M Resource Definitions (for better output) ---

# LWM2M Device Object (Object ID 3) standard resources
DEVICE_RESOURCES = {
    0: "Manufacturer", 1: "Model Number", 2: "Serial Number", 3: "Firmware Version",
    4: "Reboot", 5: "Factory Reset", 6: "Available Power Sources", 7: "Power Source Voltage",
    8: "Power Source Current", 9: "Battery Level", 10: "Memory Free", 11: "Error Code",
    12: "Reset Error Code", 13: "Current Time", 14: "UTC Offset", 15: "Timezone",
    16: "Supported Binding and Modes", 17: "Device Type", 18: "Hardware Version",
    19: "Software Version", 20: "Battery Status", 21: "Memory Total", 22: "ExtDevInfo"
}

# --- ENCODING FUNCTIONS ---

def encode_float(value):
    """Encode a float, using 4 or 8 bytes like the C implementation."""
    if not (-3.4e38 <= value <= 3.4e38): # FLT_MAX approximation
        return struct.pack('>d', float(value)) # 8-byte double
    return struct.pack('>f', float(value)) # 4-byte float

def encode_int(value):
    """Encode a signed integer, using the smallest possible size."""
    if -128 <= value <= 127:
        return struct.pack('>b', value)
    elif -32768 <= value <= 32767:
        return struct.pack('>h', value)
    elif -2147483648 <= value <= 2147483647:
        return struct.pack('>i', value)
    elif -9223372036854775808 <= value <= 9223372036854775807:
        return struct.pack('>q', value)
    else:
        raise ValueError(f"Integer {value} out of range")

def encode_uint(value):
    """Encode an unsigned integer, using the smallest possible size."""
    if 0 <= value <= 255:
        return struct.pack('>B', value)
    elif 0 <= value <= 65535:
        return struct.pack('>H', value)
    elif 0 <= value <= 4294967295:
        return struct.pack('>I', value)
    elif 0 <= value <= 18446744073709551615:
        return struct.pack('>Q', value)
    else:
        raise ValueError(f"Unsigned integer {value} out of range")

def get_lwm2m_tlv_type(lwm2m_data_type):
    """Map LWM2M data types to TLV type constants."""
    if lwm2m_data_type == LWM2M_TYPE_OBJECT: return TLV_TYPE_OBJECT
    if lwm2m_data_type == LWM2M_TYPE_OBJECT_INSTANCE: return TLV_TYPE_OBJECT_INSTANCE
    if lwm2m_data_type == LWM2M_TYPE_MULTIPLE_RESOURCE: return TLV_TYPE_MULTIPLE_RESOURCE
    if lwm2m_data_type in [LWM2M_TYPE_STRING, LWM2M_TYPE_INTEGER, LWM2M_TYPE_UNSIGNED_INTEGER,
                           LWM2M_TYPE_FLOAT, LWM2M_TYPE_BOOLEAN, LWM2M_TYPE_OPAQUE,
                           LWM2M_TYPE_OBJECT_LINK, LWM2M_TYPE_CORE_LINK]:
        return TLV_TYPE_RESOURCE
    return TLV_TYPE_RESOURCE

def create_header(lwm2m_data_type, resource_id, data_len, is_resource_instance=False):
    """Create the TLV header bytes."""
    header = bytearray()
    tlv_type = get_lwm2m_tlv_type(lwm2m_data_type)
    type_byte = tlv_type
    if is_resource_instance: type_byte = TLV_TYPE_RESOURCE_INSTANCE
    if resource_id > 0xFF: type_byte |= TLV_ID_LENGTH_MASK

    if data_len <= 7: type_byte |= data_len
    elif data_len <= 0xFF: type_byte |= 0x08
    elif data_len <= 0xFFFF: type_byte |= 0x10
    elif data_len <= 0xFFFFFF: type_byte |= 0x18
    else: raise ValueError(f"Data length {data_len} is too large for TLV encoding")

    header.append(type_byte)
    if resource_id > 0xFF: header.extend(struct.pack('>H', resource_id))
    else: header.append(resource_id)

    if data_len > 7:
        if data_len <= 0xFF: header.append(data_len)
        elif data_len <= 0xFFFF: header.extend(struct.pack('>H', data_len))
        elif data_len <= 0xFFFFFF: header.extend(struct.pack('>I', data_len)[1:])
    return bytes(header)

def tlv_serialize(data_list, is_resource_instance=False):
    result = bytearray()
    for item in data_list:
        value_bytes = b''
        item_type = item['type']
        if item_type in [LWM2M_TYPE_OBJECT_INSTANCE, LWM2M_TYPE_MULTIPLE_RESOURCE]:
            child_is_instance = (item_type == LWM2M_TYPE_MULTIPLE_RESOURCE)
            value_bytes = tlv_serialize(item['value'], is_resource_instance=child_is_instance)
        else:
            val = item['value']
            if item_type == LWM2M_TYPE_STRING: value_bytes = val.encode('utf-8')
            elif item_type == LWM2M_TYPE_INTEGER: value_bytes = encode_int(val)
            elif item_type == LWM2M_TYPE_UNSIGNED_INTEGER: value_bytes = encode_uint(val)
            elif item_type == LWM2M_TYPE_FLOAT: value_bytes = encode_float(val)
            elif item_type == LWM2M_TYPE_BOOLEAN: value_bytes = b'\x01' if val else b'\x00'
            elif item_type == LWM2M_TYPE_OPAQUE:
                if isinstance(val, str): value_bytes = bytes.fromhex(val)
                else: value_bytes = val
            else: raise ValueError(f"Unsupported LWM2M type for encoding: {item_type}")
        header = create_header(item_type, item['id'], len(value_bytes), is_resource_instance)
        result.extend(header + value_bytes)
    return bytes(result)

# --- DECODING FUNCTIONS ---

def get_tlv_type_name(type_byte):
    tlv_type = type_byte & TLV_TYPE_MASK
    types = {TLV_TYPE_OBJECT_INSTANCE: "Object Instance", TLV_TYPE_RESOURCE_INSTANCE: "Resource Instance",
             TLV_TYPE_MULTIPLE_RESOURCE: "Multiple Resource", TLV_TYPE_RESOURCE: "Resource", TLV_TYPE_OBJECT: "Object"}
    return types.get(tlv_type, f"Unknown(0x{tlv_type:02X})")

def get_lwm2m_data_type(type_byte):
    tlv_type = type_byte & TLV_TYPE_MASK
    if tlv_type == TLV_TYPE_OBJECT: return LWM2M_TYPE_OBJECT
    if tlv_type == TLV_TYPE_OBJECT_INSTANCE: return LWM2M_TYPE_OBJECT_INSTANCE
    if tlv_type == TLV_TYPE_MULTIPLE_RESOURCE: return LWM2M_TYPE_MULTIPLE_RESOURCE
    if tlv_type in [TLV_TYPE_RESOURCE, TLV_TYPE_RESOURCE_INSTANCE]: return LWM2M_TYPE_OPAQUE
    return LWM2M_TYPE_UNDEFINED

def lwm2m_decode_tlv_header(buffer, buffer_len):
    if buffer_len < 2: return None
    type_byte = buffer[0]; data_index = 2; data_type = get_lwm2m_data_type(type_byte)
    if (type_byte & TLV_ID_LENGTH_MASK):
        if buffer_len < 3: return None
        resource_id = (buffer[1] << 8) + buffer[2]; data_index += 1
    else: resource_id = buffer[1]
    length_type = type_byte & TLV_LENGTH_TYPE_MASK
    if length_type == 0x00: data_len = type_byte & TLV_LENGTH_BITS_MASK
    elif length_type == 0x08:
        if buffer_len < data_index + 1: return None
        data_len = buffer[data_index]; data_index += 1
    elif length_type == 0x10:
        if buffer_len < data_index + 2: return None
        data_len = (buffer[data_index] << 8) + buffer[data_index+1]; data_index += 2
    elif length_type == 0x18:
        if buffer_len < data_index + 3: return None
        data_len = (buffer[data_index] << 16) + (buffer[data_index+1] << 8) + buffer[data_index+2]; data_index += 3
    else: return None
    if data_index + data_len > buffer_len: return None
    return {'type_byte': type_byte, 'type_name': get_tlv_type_name(type_byte), 'data_type': data_type,
            'resource_id': resource_id, 'data_index': data_index, 'data_len': data_len, 'total_len': data_index + data_len}

def decode_integer_value(value):
    l = len(value)
    if l == 1: return struct.unpack('>B', value)[0]
    if l == 2: return struct.unpack('>H', value)[0]
    if l == 4: return struct.unpack('>I', value)[0]
    if l == 8: return struct.unpack('>Q', value)[0]
    return None

def decode_timestamp_value(value):
    ts = decode_integer_value(value)
    if ts is None: return value.hex()
    try: return f"{ts} ({datetime.fromtimestamp(ts)})"
    except: return ts

def decode_resource_value(resource_id, value, data_type=LWM2M_TYPE_OPAQUE):
    if len(value) == 0: return ""
    
    # Heuristic sets for better logic
    TEXT_RESOURCES = {0, 1, 2, 3, 4, 5, 16, 17, 18, 19, 22}
    NUMERIC_RESOURCES = {6, 7, 8, 9, 10, 11, 20, 21}
    BOOLEAN_RESOURCES = {4, 5}
    TIME_RESOURCES = {13}

    # 1. Heuristic decoding based on resource ID
    if resource_id in TEXT_RESOURCES:
        try:
            decoded = value.decode('utf-8')
            if decoded.isprintable():
                return decoded
        except:
            pass # Fall through to other decoders

    if resource_id in NUMERIC_RESOURCES:
        int_val = decode_integer_value(value)
        if int_val is not None: return int_val

    if resource_id in TIME_RESOURCES:
        return decode_timestamp_value(value)
        
    if resource_id in BOOLEAN_RESOURCES and len(value) == 1:
        return bool(value[0])

    # 2. General decoding based on length/content
    # Try float
    if len(value) == 4: return struct.unpack('>f', value)[0]
    if len(value) == 8: return struct.unpack('>d', value)[0]
        
    # Try integer
    if len(value) <= 8:
        int_val = decode_integer_value(value)
        if int_val is not None: return int_val

    # 3. Final fallback: try string, then hex
    try:
        decoded = value.decode('utf-8')
        if decoded.isprintable():
            return decoded
    except:
        pass

    return value.hex()

def parse_tlv_data(data, offset=0, depth=0, quiet=False):
    resources = {}
    indent = "  " * depth
    while offset < len(data):
        header = lwm2m_decode_tlv_header(data[offset:], len(data) - offset)
        if header is None: break
        
        if not quiet:
            print(f"{indent}Offset {offset:02d}: TLV Header 0x{header['type_byte']:02X} ({header['type_byte']:08b})")
            print(f"{indent}  Type: {header['type_name']}")
            print(f"{indent}  Resource ID: {header['resource_id']}")
            print(f"{indent}  Data Length: {header['data_len']} bytes")
        
        value_start = offset + header['data_index']
        value = data[value_start : value_start + header['data_len']]
        
        if header['data_type'] in [LWM2M_TYPE_OBJECT_INSTANCE, LWM2M_TYPE_MULTIPLE_RESOURCE]:
            if not quiet: print(f"{indent}  Parsing nested TLV data...")
            nested_resources = parse_tlv_data(value, 0, depth + 1, quiet)
            resources[header['resource_id']] = {
                'type': header['type_name'], 'data_type': header['data_type'], 'children': nested_resources,
                'resource_name': DEVICE_RESOURCES.get(header['resource_id'], f"Unknown Resource {header['resource_id']}")
            }
        else:
            decoded_value = decode_resource_value(header['resource_id'], value, header['data_type'])
            resources[header['resource_id']] = {
                'type': header['type_name'], 'data_type': header['data_type'], 'raw_value': value,
                'decoded_value': decoded_value,
                'resource_name': DEVICE_RESOURCES.get(header['resource_id'], f"Unknown Resource {header['resource_id']}")
            }
            if not quiet:
                print(f"{indent}  {resources[header['resource_id']]['resource_name']}: {decoded_value}")
                print(f"{indent}  Raw hex: {value.hex()}")
        if not quiet: print()
        offset += header['total_len']
    return resources

# --- I/O and FORMATTING ---

def print_summary(resources, depth=0):
    indent = "  " * depth
    if depth == 0: print("=== Resource Summary ===")
    for rid in sorted(resources.keys()):
        res = resources[rid]
        print(f"{indent}Resource {rid:2d}: {res['resource_name']}")
        print(f"{indent}             Type: {res['type']}")
        if 'children' in res:
            print(f"{indent}             Children:"); print_summary(res['children'], depth + 1)
        else:
            print(f"{indent}             Value: {res['decoded_value']}")
            print(f"{indent}             Raw:   {res['raw_value'].hex()}")
        print()

def resources_to_json(resources):
    json_resources = {}
    for rid, res in resources.items():
        jr = {'id': rid, 'name': res['resource_name'], 'type': res['type'], 'data_type': res.get('data_type', 'unknown')}
        if 'children' in res: jr['children'] = resources_to_json(res['children'])
        else: jr['value'] = res['decoded_value']; jr['raw_hex'] = res['raw_value'].hex()
        json_resources[str(rid)] = jr
    return json_resources

def print_json_output(resources):
    json_data = {'lwm2m_resources': resources_to_json(resources), 'total_resources': len(resources), 'timestamp': datetime.now().isoformat()}
    print("=== JSON Output ===")
    print(json.dumps(json_data, indent=2, ensure_ascii=False))

# --- MAIN LOGIC ---

def decode_lwm2m_message(hex_string, output_json=False, quiet=False):
    try: data = bytes.fromhex(hex_string.replace(' ', '').replace('\n', ''))
    except ValueError as e: print(f"Error: Invalid hex string - {e}"); return
    if not quiet:
        print("=== LWM2M TLV Decoding (Wakaama-compliant) ===")
        print(f"Total data length: {len(data)} bytes")
        print(f"Hex: {data.hex()}\n")
    if len(data) == 0: print("Error: No data provided"); return
    resources = parse_tlv_data(data, quiet=quiet)
    if resources:
        if output_json: print_json_output(resources)
        else: print_summary(resources)

def encode_lwm2m_message(json_string, quiet=False):
    try: data_to_encode = json.loads(json_string)
    except json.JSONDecodeError as e: print(f"Error: Invalid JSON input - {e}"); return
    if not quiet:
        print("=== Encoding Input (JSON) ===")
        print(json.dumps(data_to_encode, indent=2)); print()
    try:
        encoded_bytes = tlv_serialize(data_to_encode); hex_output = encoded_bytes.hex()
        print("=== Encoded TLV Data ===")
        print(f"Hex: {hex_output}")
        print(f"Length: {len(encoded_bytes)} bytes\n")
        print("=== Round-Trip Verification (Decoding) ===")
        decode_lwm2m_message(hex_output, output_json=False, quiet=True)
    except (ValueError, struct.error) as e: print(f"Error during encoding: {e}")

def main():
    parser = argparse.ArgumentParser(description='Encode/Decode LWM2M TLV messages for debugging.')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('-d', '--decode', metavar='HEX_STRING', help='Hex string to decode.')
    group.add_argument('-e', '--encode', metavar='JSON_STRING', help='JSON string to encode into TLV.')
    parser.add_argument('-j', '--json', action='store_true', help='Output decoded results as JSON.')
    parser.add_argument('-q', '--quiet', action='store_true', help='Suppress verbose parsing output (show only summary).')
    args = parser.parse_args()
    if args.decode: decode_lwm2m_message(args.decode, output_json=args.json, quiet=args.quiet)
    elif args.encode: encode_lwm2m_message(args.encode, quiet=args.quiet)

if __name__ == "__main__":
    main()
