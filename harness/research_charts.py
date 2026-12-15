"""Offline CSV validation, descriptive captions and report-ready PNGs."""
import csv
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
from io import StringIO
from pathlib import Path
import re


MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 50_000
DISPLAY_ROWS = 30
MAX_SERIES = 5
TYPES = {'line': '折线图', 'bar': '柱状图'}
NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')


def _number(value):
    # No implicit percent, grouping, formula evaluation or NaN/Inf substitution.
    if len(value) > 64 or not NUMBER.fullmatch(value):
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    if not number:
        return Decimal(0)
    return number if -300 <= number.adjusted() <= 300 else None


def _read(source):
    if source.suffix.lower() != '.csv' or not source.is_file() or source.stat().st_size > MAX_BYTES:
        raise ValueError('请选择不超过 4 MB 的 UTF-8 CSV')
    with source.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('CSV 超过 4 MB')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise ValueError('请将 CSV 另存为 UTF-8 编码') from exc
    if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', text):
        raise ValueError('CSV 包含无效控制字符')
    reader = csv.reader(StringIO(text, newline=''), strict=True)
    header = [v.strip() for v in next(reader, [])]
    if not 2 <= len(header) <= 12:
        raise ValueError('CSV 需包含标签列和 1–11 个数据列')
    if any(not h or len(h) > 64 or '\n' in h or '\r' in h for h in header) or len(set(header)) != len(header):
        raise ValueError('列名须非空、唯一，每列不超过 64 字且不换行')
    labels, columns = [], [[] for _ in header[1:]]
    for row in reader:
        if len(labels) >= MAX_ROWS:
            raise ValueError('CSV 超过 50000 行，请先筛选')
        if len(row) != len(header):
            raise ValueError(f'CSV 第 {reader.line_num} 行列数与表头不一致')
        label = row[0].strip()
        if not label or len(label) > 128 or '\n' in label or '\r' in label:
            raise ValueError(f'CSV 第 {reader.line_num} 行标签须非空、不换行且不超过 128 字')
        labels.append(label)
        for column, raw_value in zip(columns, row[1:]):
            column.append(_number(raw_value.strip()))
    if not labels:
        raise ValueError('CSV 缺少数据行')
    series = [(name, col) for name, col in zip(header[1:], columns) if any(v is not None for v in col)]
    if not series:
        raise ValueError('没有可绘制的数值列')
    return header, labels, series[:MAX_SERIES], hashlib.sha256(raw).hexdigest()


def _choose(labels):
    if len(labels) > 1:
        keys = [_number(label) for label in labels]
        if None in keys:
            try:
                keys = [date.fromisoformat(label) for label in labels]
            except ValueError:
                keys = []
        if keys and (all(a < b for a, b in zip(keys, keys[1:])) or
                     all(a > b for a, b in zip(keys, keys[1:]))):
            return 'line', '全部标签为严格有序的数字或日期'
    return 'bar', '未识别出严格有序的数字或日期序列，按类别展示'


def _caption(name, values, labels, kind):
    points = [(i, value) for i, value in enumerate(values) if value is not None]
    if not points:
        return f'{name}：图示范围内无有效值。'

    def point(pair):
        i, value = pair
        return f'第 {i + 1} 行「{labels[i]}」={value}'

    if len(points) == 1:
        return f'{name}：仅一个有效点，{point(points[0])}。'
    low = min(points, key=lambda p: p[1])
    high = max(points, key=lambda p: p[1])
    result = f'{name}：{len(points)} 个有效点，最小 {point(low)}，最大 {point(high)}（并列取首个）。'
    if kind == 'line':
        first, last = points[0], points[-1]
        result += f'首个有效点 {point(first)}，末个有效点 {point(last)}，末减首约为 {last[1] - first[1]:.8g}。'
    return result


def _render(kind, labels, series):
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new('RGB', (1500, 800), 'white')
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 23)
    colors = ('#285f9f', '#b95518', '#137861', '#8153a2', '#ad3354')
    numbers = [v for _, col in series for v in col if v is not None]
    if kind == 'bar':
        numbers.append(Decimal(0))
    lo, hi = min(numbers), max(numbers)
    # Keep rounded tick labels distinct even for near-constant measurements.
    scale = max(abs(lo), abs(hi))
    if lo == hi or hi - lo < scale / 1000:
        pad = scale / 10 or Decimal(1)
        lo, hi = lo - pad, hi + pad
    left, right, top, bottom = 205, 1460, 95, 660
    step = (right - left) / len(labels)

    def y(value):
        return bottom - float((value - lo) / (hi - lo)) * (bottom - top)

    def label(x, height, text, width, color, anchor='mm'):
        if draw.textlength(text, font=font) > width:
            while text and draw.textlength(text + '…', font=font) > width:
                text = text[:-1]
            text += '…'
        draw.text((x, height), text, anchor=anchor, font=font, fill=color)

    draw.text((30, 28), TYPES[kind], font=font, fill='#253749')
    for i in range(6):
        value = lo + (hi - lo) * i / 5
        pos = y(value)
        draw.line((left, pos, right, pos), fill='#dbe3e9', width=2)
        label(left - 14, pos, f'{value:.5g}', left - 20, '#394d61', 'rm')
    zero = y(0) if lo <= 0 <= hi else None
    if zero is not None:
        draw.line((left, zero, right, zero), fill='#68798a', width=2)
    stride = (len(labels) + 7) // 8
    for i in range(0, len(labels), stride):
        x = left + (i + .5) * step
        label(x, bottom + 34, labels[i], min(step * stride - 8, 2 * (1500 - x) - 8), '#253749')
    for n, (name, values) in enumerate(series):
        color = colors[n]
        label(150 + 300 * n, 754, name, 280, color)
        previous = None
        for i, value in enumerate(values):
            if value is None:
                previous = None  # Missing values are gaps, not interpolated observations.
                continue
            x, pos = left + (i + .5) * step, y(value)
            if kind == 'line':
                if previous is not None:
                    draw.line((previous, (x, pos)), fill=color, width=4)
                draw.ellipse((x - 5, pos - 5, x + 5, pos + 5), fill=color)
                previous = (x, pos)
            else:
                width = min(96, step * .8 / len(series))
                start = x + (n - len(series) / 2) * width
                draw.rectangle((start, min(zero, pos), start + width - 2, max(zero, pos)), fill=color)
    return image


def build_chart(path, chart_type='auto'):
    if chart_type not in ('auto', 'line', 'bar'):
        raise ValueError('图表类型仅支持 auto、line 或 bar')
    source = Path(path)
    header, labels, series, digest = _read(source)
    kind, reason = _choose(labels) if chart_type == 'auto' else (chart_type, '手动选择')
    shown = labels[:DISPLAY_ROWS]
    plotted = [(name, values[:DISPLAY_ROWS]) for name, values in series]
    if not any(v is not None for _, col in plotted for v in col):
        raise ValueError('前 30 行没有可绘制数值')
    stats, captions = [], []
    # Exact accumulation across the supported exponent range, even with cancellation.
    with localcontext() as context:
        context.prec = 2 * 300 + 64 + 5
        for name, values in series:
            valid = [v for v in values if v is not None]
            stats.append({'cells': [name, str(len(valid)), str(min(valid)), str(max(valid)),
                                    f'{sum(valid) / len(valid):.8g}', str(len(labels) - len(valid))], 'refs': []})
            captions.append(_caption(name, values[:DISPLAY_ROWS], shown, kind))
    scope = [f'数据来源：{source.name}。{TYPES[kind]}（{reason}）。横轴「{header[0]}」按原始行序等距排列，'
             f'显示前 {len(shown)} 行，统计使用全部 {len(labels)} 行；行号不含表头。',
             '最多取前五个数值列。空值、非数值、非有限值或超出范围的值不计入统计，图中留空。'
             '图注仅描述图示数据，不据此推断趋势、显著性或因果。']
    excluded = [h for h in header[1:] if h not in {name for name, _ in series}]
    if excluded:
        scope.append('无有效值或超过五列，未纳入：' + '、'.join(excluded))
    report = {
        'title': source.stem + ' 数据分析', 'workflow': 'csv', 'paper_ids': [], 'citations': [],
        'scope': scope, 'chart_type': kind, 'source_sha256': digest,
        'sections': [{'heading': f'图注 · {TYPES[kind]}（图示范围）',
                      'paragraphs': [{'text': text, 'refs': [], 'proposal': False} for text in captions],
                      'table': {'computed': True, 'columns': ['全表指标', '有效数量', '最小值', '最大值', '均值（约）', '排除数量'],
                                'rows': stats}, 'code': ''}],
    }
    return report, _render(kind, shown, plotted)
