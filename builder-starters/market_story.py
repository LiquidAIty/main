# Entity: Creative Canvas
# Relationship: Composes ordered Home slide actions, editable SVG and diagram source from a supplied market update.
# Entity: Builder Card
# Relationship: Provides Builder a stock report example that carries the original Book and source cutoff without requesting trades.
from html import escape
from json import dumps
from math import isfinite
from uuid import UUID, uuid4


def price_line(closes):
    """Use only the supplied, oldest-first observed bars."""
    if len(closes) < 2 or len(closes) > 2000 or not all(isfinite(p) and p > 0 for p in closes):
        raise ValueError("Supply 2–2000 observed closes.")
    low, high = min(closes), max(closes)
    points = " ".join(f"{20 + i*760/(len(closes)-1):.2f},{110 if high == low else 188-156*(p-low)/(high-low):.2f}"
                      for i, p in enumerate(closes))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 220">'
            f'<polyline points="{points}" fill="none" stroke="#79d0bd" stroke-width="4"/>'
            f'<text x="20" y="215" font-size="18" fill="#ecece4">{escape(str(closes[0]))} to '
            f'{escape(str(closes[-1]))} · observed closes</text></svg>')


def report(book, symbol, headline, change, risk, *, x, y):
    """Pass one authorized saved Basket. Read Home first and choose clear cover coordinates.
    For each yielded (operation, arguments), wait for success. Add the latest expectedRevision
    to each edit, use the returned revision next, and read back the cover and its pages.
    To revise an existing report, use the saved ids and baseRevision instead of creating again.
    """
    pick = next(row for row in book["candidates"] if row["symbol"] == symbol)
    source = str(UUID(book["candidateBookId"]))
    cutoff = pick["cutoff"]
    if not cutoff or not all(isinstance(s, str) and 0 < len(s.strip()) <= 120 for s in (headline, change, risk)):
        raise ValueError("Supply a dated Book and concise, sourced text.")
    chart = price_line([bar["close"] for bar in pick["history"]])
    cover = uuid4().hex
    edit = "creative_canvas.edit"
    write = "creative_canvas.write_content"
    for index, (title, caption) in enumerate([(symbol, headline), ("What changed", change), ("Risk to watch", risk)]):
        frame = uuid4().hex if index else cover
        yield edit, {"action": "create_frame", "frame": {
            "id": frame, "name": title, "parentId": cover if index else None,
            "x": (index-1)*630+10 if index else x, "y": 360 if index else y,
            "width": 600 if index else 1280, "height": 337.5 if index else 720,
            "rotation": 0, "seconds": 7, "caption": caption, "transition": "turn"}}
        scale = 600/1280 if index else 1
        def placement(left, top, width, height):
            return dict(id=uuid4().hex, frameId=frame, x=left*scale, y=top*scale,
                        width=width*scale, height=height*scale, rotation=0)
        text = placement(50, 24, 1180, 150)
        yield edit, {"action": "create_text", "object": dict(
            text, type="text", pageKey=text["id"], font="Inter", fontSize=32*scale,
            color="#edece6", bold=False, italic=False, align="left")}
        yield write, dict(pageKey=text["id"], baseRevision=None,
                          text=f"{symbol}  ·  {cutoff}  ·  {book['horizon']} × {book['timeframe']}\n{caption}")
        if not index:
            yield edit, {"action": "place_book", "object": dict(placement(50, 178, 1180, 165), symbol=symbol, bookId=source)}
        else:
            drawing = placement(60, 182, 1160, 390)
            yield edit, {"action": "create_svg" if index == 1 else "create_diagram", "object": drawing}
            content = chart if index == 1 else dumps({"nodes": [symbol, "Risk", "Review"], "edges": [[0, 1], [1, 2]]})
            yield write, dict(pageKey=drawing["id"], baseRevision=None, text=content)
