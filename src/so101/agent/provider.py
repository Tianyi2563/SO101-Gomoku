"""OpenAI-compatible multimodal chat-completions transport."""
import json
import os
from urllib.request import Request, urlopen


def chat(messages, tools=None):
    key = os.environ.get('JARVIS_MODEL_KEY')
    url = os.environ.get('JARVIS_MODEL_URL')
    model = os.environ.get('JARVIS_MODEL_NAME')
    if not all((key, url, model)):
        raise ValueError('请设置 JARVIS_MODEL_KEY、JARVIS_MODEL_URL、JARVIS_MODEL_NAME')
    payload = {'model': model, 'messages': messages}
    if tools:
        payload['tools'] = tools
        payload['tool_choice'] = 'auto'
    req = Request(url, data=json.dumps(payload, ensure_ascii=False).encode(),
                  headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}, method='POST')
    with urlopen(req, timeout=90) as response:
        data = json.load(response)
    return data['choices'][0]['message']
