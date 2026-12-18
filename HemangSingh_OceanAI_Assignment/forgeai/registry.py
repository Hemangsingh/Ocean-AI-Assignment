import ast
import json
import math
import operator
from datetime import date
from urllib.parse import urlencode
from urllib.request import urlopen


TOOLS = {
    "csv_lookup": {"purpose": "Find a specific record in a document CSV", "args": {"query": "exact field value"}},
    "calculator": {"purpose": "Compute arithmetic using operands from evidence", "args": {"expression": "arithmetic expression"}},
    "current_date": {"purpose": "Get the current local calendar date", "args": {}},
    "weather": {"purpose": "Get current conditions from Open-Meteo", "args": {"latitude": "number", "longitude": "number"}},
}
OPERATIONS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def calculate(node):
    if isinstance(node, ast.Constant) and type(node.value) in {int, float} and abs(node.value) <= 1e12:
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        operand = calculate(node.operand)
        return -operand if isinstance(node.op, ast.USub) else operand
    if isinstance(node, ast.BinOp) and type(node.op) in OPERATIONS:
        value = OPERATIONS[type(node.op)](calculate(node.left), calculate(node.right))
        if math.isfinite(value) and abs(value) <= 1e15:
            return value
    raise ValueError("Unsupported operation or value outside calculator limits.")


def run_tool(name, args, corpus):
    if name == "csv_lookup":
        query = args["query"].strip().casefold()
        if not query:
            raise ValueError("Lookup value is empty.")
        matches = []
        for source, rows in corpus.tables.items():
            for number, row in enumerate(rows, 1):
                if any(isinstance(value, str) and value.casefold().strip() == query for value in row.values()):
                    matches.append({"document": source, "record": number, "values": row})
                    if len(matches) == 8:
                        return matches
        return matches
    if name == "calculator":
        expression = args["expression"]
        if not isinstance(expression, str) or len(expression) > 100:
            raise ValueError("Invalid arithmetic expression.")
        return calculate(ast.parse(expression, mode="eval").body)
    if name == "current_date":
        return date.today().isoformat()
    latitude, longitude = float(args["latitude"]), float(args["longitude"])
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("Invalid coordinates.")
    query = urlencode({"latitude": latitude, "longitude": longitude, "current": "temperature_2m,wind_speed_10m"})
    with urlopen("https://api.open-meteo.com/v1/forecast?" + query, timeout=12) as response:
        data = json.load(response)
    return {"current": data["current"], "units": data["current_units"]}
