"""Branch Directory API: the service published from the provider VPC (VPC-P).

It is reached only through AWS PrivateLink. There is no route between VPC-P
and any other VPC, so this small API proves that a service can be shared
without connecting two networks.
"""
from flask import Flask, jsonify

app = Flask(__name__)

DIRECTORY = [
    {"branch": "Cairo HQ (cloud)", "it_contact": "it.admin@example.com", "extension": "2400"},
    {"branch": "Smart Village office", "it_contact": "sv.it@example.com", "extension": "2410"},
    {"branch": "Dev and test", "it_contact": "dev.it@example.com", "extension": "2420"},
]


@app.get("/v1/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/v1/directory")
def directory():
    return jsonify(DIRECTORY)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8080)
