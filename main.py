import base64
import zlib
import struct


def decode_skill_hash(encoded: str) -> dict:
    """
    解码 DNF 技能加点编码。

    编码流程: base64 -> zlib decompress -> 二进制
    二进制结构:
      [0xF3] [Header 14B] [UTF-16LE 角色名]
      [Section1: N个(技能索引,等级)对]
      [Section2: 进化 | 强化 | 键位 | 其他]
      [零填充] [0xF3]

    Section1 中每个 uint16 的高字节=数据值，低字节=标志位。
    Section2 按字节读取，包含三部分定长子结构。
    """
    raw = zlib.decompress(base64.b64decode(encoded))
    header = _parse_header(raw)

    data = raw[14 + header['name_byte_len']:]
    if len(data) % 2:
        data += b'\x00'

    uint16s = [struct.unpack_from('<H', data, i)[0] for i in range(0, len(data), 2)]
    high = [v >> 8 for v in uint16s]
    low = [v & 0xFF for v in uint16s]

    num_pairs = high[0]
    skills = []
    for p in range(num_pairs):
        i = 1 + p * 2
        if i + 1 >= len(high):
            break
        skills.append({
            'skill_index': high[i],
            'level': high[i + 1],
            'skill_flag': low[i],
            'level_flag': low[i + 1],
        })

    sec2_bytes = data[(1 + num_pairs * 2) * 2:]
    evolutions, enhancements, keybinds, remaining = _parse_section2(sec2_bytes)

    return {
        'header': header,
        'skills': skills,
        'evolutions': evolutions,
        'enhancements': enhancements,
        'keybinds': keybinds,
        'section2_remaining': remaining,
        'raw_size': len(raw),
    }


def _parse_header(raw: bytes) -> dict:
    nlen = raw[13]
    return {
        'magic': raw[0],
        'version': raw[1],
        'job_bytes': (raw[2], raw[3]),
        'level': raw[5],
        'job_marker': chr(raw[8]),
        'name': raw[14:14 + nlen].decode('utf-16-le'),
        'name_byte_len': nlen,
    }


def _parse_section2(sec2: bytes):
    """
    Section2 子结构:
      byte[0]:  标记位
      byte[1]:  进化数量 E
      byte[2..2+3E-1]:  E 个进化条目，每条 3 字节 (技能索引, 标志, 类型-1)
      byte[2+3E]:  强化数量 H
      byte[2+3E+1..2+3E+3H]:  H 个强化条目，每条 3 字节
      byte[2+3E+3H+1]:  键位数量 K (固定 0x0E=14)
      byte[..+2K]:  K 个键位条目，每条 2 字节 (技能索引, 标志)
      剩余: 其他数据
    """
    if len(sec2) < 2:
        return [], [], [], sec2

    off = 0
    off += 1  # byte[0]: marker

    evo_count = sec2[off]; off += 1
    evolutions = []
    for _ in range(evo_count):
        if off + 3 > len(sec2):
            break
        evolutions.append({
            'skill_index': sec2[off],
            'flag': sec2[off + 1],
            'type': sec2[off + 2] + 1,
        })
        off += 3

    if off >= len(sec2):
        return evolutions, [], [], b''

    enh_count = sec2[off]; off += 1
    enhancements = []
    for _ in range(enh_count):
        if off + 3 > len(sec2):
            break
        enhancements.append({
            'skill_index': sec2[off],
            'flag': sec2[off + 1],
            'type': sec2[off + 2] + 1,
        })
        off += 3

    if off >= len(sec2):
        return evolutions, enhancements, [], b''

    key_count = sec2[off]; off += 1
    keybinds = []
    for slot in range(key_count):
        if off + 2 > len(sec2):
            break
        idx = sec2[off]
        flag = sec2[off + 1]
        keybinds.append({
            'slot': slot,
            'skill_index': idx if idx != 0 else None,
            'flag': flag,
        })
        off += 2

    remaining = sec2[off:]
    return evolutions, enhancements, keybinds, remaining


def print_decoded(encoded: str):
    """解码并打印技能编码的全部信息。"""
    r = decode_skill_hash(encoded)
    h = r['header']

    print("=" * 70)
    print("DNF 技能加点编码解析")
    print("=" * 70)

    print(f"\n【角色信息】")
    print(f"  角色名:     {h['name']}")
    print(f"  等级:       {h['level']}")
    print(f"  职业字节:   ({h['job_bytes'][0]:#04x}, {h['job_bytes'][1]:#04x})")
    print(f"  编码版本:   {h['version']}")
    print(f"  数据大小:   {r['raw_size']} bytes")

    invested = [s for s in r['skills'] if s['level'] > 1]
    lv1 = [s for s in r['skills'] if s['level'] == 1]
    print(f"\n【技能加点】共 {len(r['skills'])} 个技能 "
          f"({len(invested)} 个主动投入, {len(lv1)} 个1级)")

    print(f"\n  主动投入技能 (等级 > 1):")
    for s in sorted(invested, key=lambda x: -x['level']):
        f = ""
        if s['skill_flag']: f += f" sf={s['skill_flag']}"
        if s['level_flag']: f += f" lf={s['level_flag']}"
        print(f"    技能 0x{s['skill_index']:02X}  Lv.{s['level']:<3d}{f}")

    print(f"\n  1级技能 ({len(lv1)} 个): "
          + ", ".join(f"0x{s['skill_index']:02X}" for s in lv1))

    print(f"\n【进化选择】({len(r['evolutions'])} 个)")
    for e in r['evolutions']:
        t = "选项一" if e['type'] == 1 else "选项二"
        print(f"    技能 0x{e['skill_index']:02X}  {t}")

    print(f"\n【强化选择】({len(r['enhancements'])} 个)")
    for e in r['enhancements']:
        t = f"类型{e['type']}"
        print(f"    技能 0x{e['skill_index']:02X}  {t}")

    active = [k for k in r['keybinds'] if k['skill_index'] is not None]
    print(f"\n【快捷键】({len(active)}/{len(r['keybinds'])} 槽位已使用)")
    for k in r['keybinds']:
        if k['skill_index'] is not None:
            f = f" (flag={k['flag']})" if k['flag'] else ""
            print(f"    槽位 {k['slot']:2d}: 技能 0x{k['skill_index']:02X}{f}")
        else:
            print(f"    槽位 {k['slot']:2d}: (空)")

    print()


if __name__ == '__main__':
    test_hashes = [
        ("Mayvin♥",
         "eJyNzT1LwgEUhfHf8QVU0hqKsAZpyDYJ+gTikkRrS5NDg/hCGkR9Jdf2vpBCg9Qcf4No7IHLhcN57t1WpPzk5YZo3Rp59Wxs7qFbOrdUtdD0qK6UIx8OrB37EiMnNjrutQ11XUvqLsw1zPRMXepqpCOppmriKmMxEGcaTh3aL76KptgTNUlFrERf0pa8izc1veJOMXU2MmIoa8prZkxpdQyMXSuo6e/2D5+Fsza0UMpIfRfemZqZYPVbXP6R/sv2G6b+INw="),
        ("「傀儡妹妹」",
         "eJydjr1OwmAAAO9aMYrFGFNjMIbEQRMN9Cv4Q8UHcAAUTDqwNL6Di6Oj8CiuTiyOvhAvYBh19MYbLrfaiKP4hdchSJLkb5OT6XK2nDXy9gULa8xt8O42A6XigJJD7tmj8Ihb5UYZ0qTvGd9I4JwMmVLnEXlAxmSOkA4Z10oPaROYIF0uiahzp1y5SabkpLSQDyTlmH0kRk6RJvKFfLJFguwgtUIDVKyPSohLrCDAbmGPvoEOz8xN6VIxYszAxbpZ8sRvWkR/zH9Y/QAvPRvl"),
        ("西瓜",
        "eJy1xzFOwlAAgOH/hzbAs7QsxqCDcYDEkMhbSKBX8BS2A1MHo4Obszdourswkbh7Em/RkYXEO/BtX5+kyfCNj2eQ8efX3/sR4uSB2tTKKS9O6Ly28MYTM1pv3SM1czKXbHi0YWXJkxLYEY1Er5DEwCuBewKpI7bojMAAPSALNEfv0Az9RX4Ys0YTNG2lkE4bzHTY/b+EfEdJa2HnNxDZ0JAJtUBlxWX0Z3XoGMU=")
    ]

    for label, h in test_hashes:
        print(f"\n>>> 测试: {label}")
        print_decoded(h)
