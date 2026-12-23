"""Says which files came, and gives a picture and a table back."""

import base64

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def run(message, context):
    with open("dot.png", "wb") as file:
        file.write(PNG)
    with open("table.csv", "w", encoding="utf-8") as file:
        file.write("a,b\n")
    context.file("dot.png")
    context.file("table.csv")
    return f"{message.strip()}: " + ", ".join(f"{one['name']} {one['type']}" for one in context.files)
