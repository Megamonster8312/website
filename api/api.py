import os
from flask import Flask, Response, request

app = Flask(__name__)

SHUTDOWN_MESSAGE = (
    "MGST Retail has permanently closed operations. "
    "All retail licensing systems, product distributions, and whitelist services have been discontinued."
)

@app.route("/", defaults={"path": ""}, methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
@app.route("/<path:path>", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
def shutdown(path):
    response = Response(SHUTDOWN_MESSAGE, status=410, mimetype="text/plain")
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response

if __name__ == "__main__":
    port = int(os.environ.get("SERVER_PORT", os.environ.get("PORT", 9021)))
    app.run(host="0.0.0.0", port=port, debug=False)
