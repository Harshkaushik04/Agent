import os
from dotenv import load_dotenv
import requests
from pymongo import MongoClient
import uuid
import os
load_dotenv("../../../.env")
DEEPSEEK_API_KEY=os.environ.get("DEEPSEEK_WEB_SEARCH_API_KEY")
mongo_url=os.environ.get("MONGO_BASE_URL")
mongo_database_name=os.environ.get("MONGO_DATABASE_NAME")
def normal_search(search_query:str,num_results:int,mongo_collection_name:str):
    response = requests.post(
        "https://api.deepseek.com/v1/tools/search",
        headers={
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        },
        json={
            "query": search_query,
            "count": num_results,
            "need_content": True,
        },
    )
    response.raise_for_status()
    input_id = str(uuid.uuid4()) #unique for each search query/tool call
    mongo_collection=MongoClient(mongo_url)[mongo_database_name][mongo_collection_name]
    data=response.json()
    results=data["results"]
    for result in results:
        mongo_collection.insert_one({
            "input_id":input_id,
            "type":"search_query",
            "actual_input":search_query,
            "title":result["title"],
            "content":result["content"],
            "summary":result["summary"],
            "metadata":{
                "site_name":result["site_name"],
                "site_icon":result["site_icon"],
                "rerank_score":result["rerank_score"],
                "date":result["date"],
                "url":result["url"],
                "authority":result["authority"]
            }
        })
normal_search("is iron man coming back in doomsday?",10,"temp")