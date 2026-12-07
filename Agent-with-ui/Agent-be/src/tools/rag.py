from pymongo import MongoClient
from langchain_text_splitters import RecursiveCharacterTextSplitter
import os
import uuid
import chromadb
from dotenv import load_dotenv

load_dotenv("../../../.env")
mongo_url=os.environ.get("MONGO_BASE_URL")
mongo_database_name=os.environ.get("MONGO_DATABASE_NAME")
rag_mongo_collection_name=os.environ.get("MONGO_RAG_COLLECTION_NAME")
chroma_host=os.environ.get("CHROMA_HOST")
chroma_port=os.environ.get("CHROMA_PORT")
PARENT_CHUNK_SIZE=1000
CHILD_CHUNK_SIZE=200
CHILD_CHUNK_OVERLAP=30

# given by gemini
def vectors_comparison(child_texts,query,embedding_model):
    q_vec = embedding_model.encode(
        [query],
        prompt_name="query",
        normalize_embeddings=True,
        show_progress_bar=False,
    )[0]  # shape: (1024,)

    child_vecs = embedding_model.encode(
        child_texts,
        batch_size=32,
        normalize_embeddings=True,
        show_progress_bar=False,
    )  # shape: (num_children, 1024)

    scores = child_vecs @ q_vec                     # Exact cosine similarity
    ranked_child_idxs = np.argsort(scores)[::-1]    # Highest score first
    return ranked_child_idxs
# [sidenote] ensure that final entry in mongo/chroma splitted text/embeddings db always contain atleast these fields: title,content,summary,metadata,input_id,pc_id,cc_id,  _id[default in mongo]
def rag(embedding_model,re_ranker_model,mongo_collection_name_filter_entry_rules,search_query,chunking_rule,parent_chunk_size,child_chunk_size,child_chunk_overlap,mongo_in_ram=True):
    '''
    @mongo_collection_name_filter_entry_rules: 
    [
        {   
            collection_name:<string>,
            filter_entry_rules:<json[]>(list of jsons)
        }
    ]
    '''
    if(child_chunk_overlap>=child_chunk_size):
        return {
            "valid":False,
            "reason":"child chunk overlap is greater child chunk size"
            }
    elif(child_chunk_size>parent_chunk_size):
        return {
            "valid":False,
            "reason":"child chunk size is greater than parent chunk size"
        }
    if not mongo_in_ram:
        parent_text_splitter = RecursiveCharacterTextSplitter(separators=["\n","\n\n",""," "], chunk_size=PARENT_CHUNK_SIZE)
        child_text_splitter = RecursiveCharacterTextSplitter(separators=["\n","\n\n",""," "], chunk_size=CHILD_CHUNK_SIZE)
        collection_name=element.collection_name
        mongo_client=MongoClient(mongo_url)
        mongo_collection=mongo_client[mongo_database_name][collection_name]
        rag_mongo_collection=mongo_client[mongo_database_name][rag_mongo_collection_name]
        chroma_client=chromadb.HttpClient(host=chroma_host,port=chroma_port)
        chroma_collection=chroma_client.get_or_create_collection(chroma_collection_name)
        if chunking_rule=="by_entry":
            for element in mongo_collection_name_filter_entry_rules:
                filter_entry_rules=element.filter_entry_rules
                final_docs=[]
                for filter_entry_rule in filter_entry_rules:
                    docs=list(mongo_collection.find(filter_entry_rule))
                    final_docs+=docs
            final_docs=list(set(final_docs))
            aggregate_splitted_docs=[]
            for doc in final_docs:
                splitted_docs=parent_text_splitter.split_text(doc["content"])
                pc_id=str(uuid.uuid4())
                for splitted_doc in splitted_docs:
                    aggregate_splitted_doc=doc
                    aggregate_splitted_doc["content"]=splitted_doc
                    aggregate_splitted_doc["pc_id"]=pc_id
                    aggregate_splitted_docs.append(aggregate_splitted_doc)
            final_splitted_docs=[]
            for doc in aggregate_splitted_docs:
                splitted_docs=child_text_splitter.split_text(doc["content"])
                cc_id=str(uuid.uuid4())
                for splitted_doc in splitted_docs:
                    final_splitted_doc=doc
                    final_splitted_doc["content"]=splitted_doc
                    final_splitted_doc["cc_id"]=cc_id
                    final_splitted_docs.append(final_splitted_doc)
            texts=[]
            for doc in final_splitted_docs:
                rag_mongo_collection.insert_one(doc)
                embedding=embedding_model.create_embedding(doc["content"])
                texts+=[doc["content"]]
            vectors_comparison(texts,search_query,embedding_model)
        return ""