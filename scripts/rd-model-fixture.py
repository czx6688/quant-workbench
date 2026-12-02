"""Local Chat Completions fixture for the isolated RD-Agent container acceptance."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "embedding" in self.path:
            response={"data":[{"object":"embedding","index":0,"embedding":[0.1,0.2]}],"usage":{"prompt_tokens":1,"total_tokens":1}}
        else:
            text=json.dumps(body.get("messages",[]),ensure_ascii=False)
            if "rolling_min" in text:
                output={"items":[{"name":"RD 合成反转","reason":"用于验证短期反转假设的合成夹具","category":"价量",
                                  "expression":{"op":"reversal","window":3}}]}
            else:
                output=dict.fromkeys(("hypothesis","reason","concise_reason","concise_observation","concise_justification","concise_knowledge"),"Short-term reversal on synthetic prices")
            response={"id":"chat-test","object":"chat.completion","created":1,"model":"gpt-4o",
                      "choices":[{"index":0,"message":{"role":"assistant","content":json.dumps(output)},"finish_reason":"stop"}],
                      "usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}}
        if body.get("stream") and "choices" in response:
            chunk={"id":"chat-test","object":"chat.completion.chunk","model":"gpt-4o","created":1,
                   "choices":[{"index":0,"delta":{"role":"assistant","content":json.dumps(output)},"finish_reason":None}]}
            final=dict(chunk,choices=[{"index":0,"delta":{},"finish_reason":"stop"}])
            data=("data: "+json.dumps(chunk)+"\n\ndata: "+json.dumps(final)+"\n\ndata: [DONE]\n\n").encode()
            mime="text/event-stream"
        else:
            data=json.dumps(response).encode()
            mime="application/json"
        self.send_response(200)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__=="__main__":
    HTTPServer(("0.0.0.0",8080),Handler).serve_forever()
