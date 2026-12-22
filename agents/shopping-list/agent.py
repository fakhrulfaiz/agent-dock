def run(message, context):
    context.step("Reading the list")
    items = [said["content"] for said in context.history if said["role"] == "user"]

    context.step("Writing the list")
    yield "Your list:\n"
    for item in [*items, message]:
        yield f"- {item}\n"
