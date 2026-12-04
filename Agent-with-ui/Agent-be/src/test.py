import requests
import os
from dotenv import load_dotenv
load_dotenv("./../../.env")
opencode_go_api_key=os.environ.get("OPENCODE_GO_API_KEY")
response=requests.post("https://opencode.ai/inference/openai/v1/chat/completions",
                              headers={
                                  'Authorization':f'Bearer {opencode_go_api_key}',
                                  'Content-Type': 'application/json'
                              },
                              json={
                                  "model": "deepseek-v4.1-flash-1017",
                                  "reasoning_effort":"high",
                                  "messages": [{ "role": "user", "content": "compare between muse ember and deepseek v4.1 flash" }]
                              })
print(response)