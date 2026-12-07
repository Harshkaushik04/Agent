import sys
import gc
from contextlib import asynccontextmanager,redirect_stdout, redirect_stderr
from fastapi import FastAPI, HTTPException,Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from py_types import *
import json
import signal
import threading
import time
import io
from tools.legacy.search_query_generation import i_search_query_generation
from tools.legacy.file_checker import file_checker
from tools.legacy.generation_from_context import i_generation_from_context
from tools.legacy.html_cleaner import i_html_cleaner
from tools.legacy.make_rag_database import i_make_rag_database
from tools.legacy.merged_files import merge_files
from tools.legacy.model import i_run_model,load_model,clean_memory
from tools.legacy.question_answer import i_question_answer
from tools.legacy.read_file import read_file
from tools.legacy.write_file import write_file
from tools.legacy.retrieval_from_database import i_retrieval_from_database
from tools.legacy.search_engine_1 import i_search_engine_1
from tools.legacy.search_engine_2 import i_search_engine_2
from tools.legacy.summarise import i_summarise
from helper_functions import *
from openai import OpenAI
from dotenv import load_dotenv
import os
import requests
import uuid

from llama_cpp import Llama, LlamaGrammar
from gbnf_schema import GBNF_SCHEMA

# Grammer=LlamaGrammar.from_string(GBNF_SCHEMA)
Grammer=None

load_dotenv("../../.env")

opencode_go_api_key=os.environ.get("OPENCODE_GO_API_KEY")
llm_lock = threading.Lock()
shutting_down = False
current_generation = False

local_models=["Qwen3.5-9B-Q4_K_M","qwen2.5-7b-instruct-q4_k_m","DeepSeek-R1-Distill-Qwen-7B-Q4_K_M"]
cloud_models=["deepseek-v4.1-flash-1017-low","deepseek-v4.1-flash-1017-medium","deepseek-v4.1-flash-1017-high","deepseek-v4.1-flash-1017-max"]
local_models_to_path={
    "Qwen3.5-9B-Q4_K_M":"/home/harsh/RAG/models/Qwen3.5-9B-Q4_K_M.gguf",
    "qwen2.5-7b-instruct-q4_k_m":"not-available",
    "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M":"not-available"
}

def handle_shutdown(sig, frame):
    global shutting_down

    if shutting_down:
        return

    print(f"\n[SYSTEM] Received signal {sig}, shutting down safely...")
    shutting_down = True

    # Wait for generation to finish (max 10s)
    start = time.time()
    while current_generation and time.time() - start < 10:
        print("[SYSTEM] Waiting for generation to finish...")
        time.sleep(0.5)

    try:
        clean_memory()
    finally:
        print("[SYSTEM] Exit.")
        sys.exit(0)

signal.signal(signal.SIGTERM, handle_shutdown)  # kill PID
signal.signal(signal.SIGINT, handle_shutdown)   # Ctrl+C
signal.signal(signal.SIGHUP, handle_shutdown)   # terminal close / SSH drop

import torch

from llama_cpp import Llama, GGML_TYPE_Q8_0

# --- CONFIGURATION ---
DEEPSEEK_REASONING_EFFORT="high"
# MODEL_PATH = "/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"
MODEL_PATH="/home/harsh/RAG/models/Qwen3.5-9B-Q4_K_M.gguf"
N_CTX = 20000
MAX_TOKENS=4196
TEMPERATURE=0.6
HOST = "0.0.0.0"
PORT = 5000

client = OpenAI(
  base_url="https://openrouter.ai/api/v1",
  api_key=os.getenv("OPENROUTER_API_KEY"),
)

# Global variable to hold the model
llm = None

# --- MEMORY CLEANUP FUNCTION ---
def clean_memory():
    """Forcefully frees VRAM for other models (embeddings)."""
    global llm
    if llm:
        print(" Closing LlamaCPP model...")
        llm.close()
        del llm
        llm = None
    
    # Python Garbage Collection
    gc.collect()
    
    # PyTorch CUDA Cache (Critical for embedding models)
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        
    print("✨ [SYSTEM] Memory/VRAM Forcefully Cleared.")

# --- HELPER: LOAD MODEL ---
def load_model(model):
    global llm
    if llm is not None:
        print(" Model is already loaded.")
        return

    print(f" Loading model into VRAM: {MODEL_PATH}")
    if model not in local_models_to_path.keys():
        print("this local model is not available")
        return
    model_path=local_models_to_path(model)
    if model_path=="not-available":
        print("this local model is not available")
        return
    llm = Llama(
        model_path=model_path,
        n_ctx=N_CTX,
        n_gpu_layers=-1,
        flash_attn=True,
        # Using Q8_0 as discussed for stability with high context
        type_k=GGML_TYPE_Q8_0, 
        type_v=GGML_TYPE_Q8_0,
        n_batch=512,
        verbose=False
    )
    print("Model loaded and ready!")

async def extract_output(func:str,inputs:dict[str,str]):
    print("func:",func,"\ninputs:",inputs)
    if(func=="search_query_generation" or func=="generation_from_context" or func=="question_answer" 
       or func=="summarise"):
        inputs["llm"]=llm
    if(func=="retrieval_from_database"):
        inputs["gen_llm"]=llm
    capture = io.StringIO()
    with redirect_stdout(capture), redirect_stderr(capture):
        match func:
            case "search_query_generation":
                output=i_search_query_generation(**inputs)
            case "search_engine_1":
                output=await i_search_engine_1(**inputs)
            case "search_engine_2":
                output=await i_search_engine_2(**inputs)
            case "html_cleaner":
                output=i_html_cleaner(**inputs)
            case "write_file":
                output=write_file(**inputs)
            case "read_file":
                output=read_file(**inputs)
            case "merge_files":
                output=merge_files(**inputs)
            case "make_rag_database":
                output=i_make_rag_database(**inputs)
            case "retrieval_from_database":
                output=i_retrieval_from_database(**inputs)
            case "generation_from_context":
                output=i_generation_from_context(**inputs)
            case "file_checker":
                output=file_checker(**inputs)
            case "question_answer":
                output=i_question_answer(**inputs)
            case "summarise":
                output=i_summarise(**inputs)
            case _:
                output="function not implemented right now"
    print_output = capture.getvalue()
    print_output=to_str(print_output)
    output=to_str(output)
    return output,print_output

def convert_to_qwen_styled_prompt(prompt:str):
    final_prompt="<|im_start|>"+prompt
    return final_prompt

# # --- LIFECYCLE MANAGEMENT ---
# @asynccontextmanager
# async def lifespan(app: FastAPI):
#     # Startup: Load model automatically
#     load_model()
#     yield
#     # Shutdown: Clean up
#     clean_memory()

app = FastAPI() # earlier, an argument was there lifespan=lifespan


# --- NEW ROUTES ---

# --- ADD THIS HANDLER ---
@app.exception_handler(RequestValidationError)
async def debug_validation_exception_handler(request: Request, exc: RequestValidationError):
    # 1. Get the raw body bytes
    body = await request.body()
    
    # 2. Decode it to string (so you can read it)
    body_str = body.decode("utf-8")
    
    # 3. Print it to your server console
    print(f"\n--- 422 VALIDATION ERROR ---")
    print(f"URL: {request.url}")
    print(f"RAW BODY RECEIVED:\n{body_str}")
    print(f"PYDANTIC ERRORS:\n{exc.errors()}")
    print(f"----------------------------\n")

    # 4. Return the standard 422 response so the frontend still knows it failed
    return JSONResponse(
        status_code=422,
        content={"detail": exc.errors(), "body_received": body_str},
    )
# ------------------------

@app.post("/close-model")
async def close_model_route():
    """Free up VRAM so you can load your embedding model."""
    clean_memory()
    return {"status": "success", "message": "Model closed. VRAM cleared."}

# @app.post("/open-model")
# async def open_model_route():
#     """Reload the LLM when you are done with embeddings."""
#     load_model()
#     return {"status": "success", "message": "Model reloaded."}

async def model_routing(prompt,model,session_id):
    # Stream to stdout for debugging
    if model == "/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf" or model == "Qwen3.5-9B-Q4_K_M":
        stream = llm(
            prompt,
            max_tokens=MAX_TOKENS,
            temperature=TEMPERATURE,
            stop=["<|im_end|>", "# END OF OUTPUT #"],
            stream=True,
            grammar=Grammer
        )
        return stream
    elif model == "/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf":
        stream = llm(
            prompt,
            max_tokens=MAX_TOKENS,
            temperature=TEMPERATURE,
            stop=["<|im_end|>"],
            stream=True,
            grammar=Grammer
        )
        return stream
    elif model == "deepseek-v4.1-flash-1017-high":
        res=requests.post("https://opencode.ai/inference/go/openai/v1/chat/completions",
                        headers={
                            'Authorization':f'Bearer {opencode_go_api_key}',
                            'Content-Type': 'application/json',
                            'x-opencode-session':session_id
                        },
                        json={
                            "model": "deepseek-v4.1-flash",
                            "reasoning_effort":"high",
                            "messages": [{ "role": "user", "content": prompt }]
                        },timeout=180)
        res.raise_for_status()
        msg = res.json()["choices"][0]["message"]
        return [msg.get("reasoning_content") or "", msg.get("content") or ""]
    elif model == "deepseek-v4.1-flash-1017-max":
        res=requests.post("https://opencode.ai/inference/go/openai/v1/chat/completions",
                        headers={
                            'Authorization':f'Bearer {opencode_go_api_key}',
                            'Content-Type': 'application/json',
                            'x-opencode-session':session_id
                        },
                        json={
                            "model": "deepseek-v4.1-flash",
                            "reasoning_effort":"max",
                            "messages": [{ "role": "user", "content": prompt }]
                        },timeout=180)
        res.raise_for_status()
        msg = res.json()["choices"][0]["message"]
        return [msg.get("reasoning_content") or "", msg.get("content") or ""]
    elif model == "deepseek-v4.1-flash-1017-low":
        res=requests.post("https://opencode.ai/inference/go/openai/v1/chat/completions",
                        headers={
                            'Authorization':f'Bearer {opencode_go_api_key}',
                            'Content-Type': 'application/json',
                            'x-opencode-session':session_id
                        },
                        json={
                            "model": "deepseek-v4.1-flash",
                            "reasoning_effort":"low",
                            "messages": [{ "role": "user", "content": prompt }]
                        },timeout=180)
        res.raise_for_status()
        msg = res.json()["choices"][0]["message"]
        return [msg.get("reasoning_content") or "", msg.get("content") or ""]
    elif model == "deepseek-v4.1-flash-1017-medium":
        res=requests.post("https://opencode.ai/inference/go/openai/v1/chat/completions",
                        headers={
                            'Authorization':f'Bearer {opencode_go_api_key}',
                            'Content-Type': 'application/json',
                            'x-opencode-session':session_id
                        },
                        json={
                            "model": "deepseek-v4.1-flash",
                            "reasoning_effort":"medium",
                            "messages": [{ "role": "user", "content": prompt }]
                        },timeout=180)
        res.raise_for_status()
        msg = res.json()["choices"][0]["message"]
        return [msg.get("reasoning_content") or "", msg.get("content") or ""]
    else:
        print("models other than qwen/deepseek not supported yet")
        return "no"

# --- GENERATE ROUTE (Updated with Safety Check) ---
@app.post("/generate-working-memory")
async def generate_working_memory(request:GenerateWorkingMemoryRequest):
    print(f"[entered-generate_working_memory]")
    global llm,current_generation,shutting_down
    if shutting_down:
        raise HTTPException(status_code=503,detail="py server shut down")
    model=request.model
    # Safety Check
    if model in local_models:
        load_model(model)
        if llm is None:
            clean_memory()
            return {
                "valid":False
            }
    with llm_lock:
        current_generation=True
        try:
            state=request.state
            feedback=request.feedback
            session_id=request.sessionId
            json_state=state.model_dump_json()
            pre_prompt = make_generate_working_memory_prompt(json_state,feedback)
            if(model == "Qwen3.5-9B-Q4_K_M" or model == "/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf" or model == "/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"):
                prompt = convert_to_qwen_styled_prompt(pre_prompt)
            else:
                 prompt=pre_prompt
            print("prompt:",prompt)
            # print(f"\n--- NEW REQUEST [Chat Length: {len(request.history)}] ---")
            ans=await model_routing(prompt,model,session_id)
            if ans=="no":
                 clean_memory()
                 return {
                            "stateUpdationObject":[],
                            "valid":True
                        }
            full_text = ""
            if(model == "Qwen3.5-9B-Q4_K_M" or model == "/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf" or model == "/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"):
                for output in ans:
                    if shutting_down:
                        print("[SYSTEM] Generation interrupted")
                        break
                    token = output['choices'][0]['text']
                    sys.stdout.write(token)
                    sys.stdout.flush()
                    full_text += token

                print("\n------------------------------------------------\n")
            else:
                 full_text="<think>"+ans[0]+"</think>"+ans[1]
        finally:
            current_generation=False
    
    thought, answer = parse_deepseek_response(full_text)
    output_state_updation_object=[]
    try:
        output_state_updation_object=extract_json_from_markdown(answer)
    except json.JSONDecodeError as e:
        print(f"json parsing error in [generate_working_memory]:\n {e}")
    clean_memory()
    return {
        "stateUpdationObject":output_state_updation_object,
        "valid":True
    }

@app.post("/execute")
async def execute(request:ExecuteRequest):
    print(f"[entered-execute]")
    global llm,current_generation,shutting_down
    if shutting_down:
        raise HTTPException(status_code=503,detail="py server shut down")
    model=request.model
    # Safety Check
    if model in local_models:
        load_model(model)
        if llm is None:
            clean_memory()
            return {
                "valid":False
            }
    with llm_lock:
        current_generation=True
        try:
            state=request.state
            feedback=request.feedback
            session_id=request.sessionId
            json_state=state.model_dump_json()
            current_function=state.current_function_to_execute.function_name
            inputs=state.current_function_to_execute.inputs
            func_output,func_print_output=await extract_output(current_function,inputs)

            pre_prompt = make_execute_prompt(json_state,func_output,func_print_output,feedback)
            if(model == "Qwen3.5-9B-Q4_K_M" or model == "/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf" or model == "/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"):
                prompt = convert_to_qwen_styled_prompt(pre_prompt)
            else:
                 prompt=pre_prompt
            print("prompt:",prompt)
            # print(f"\n--- NEW REQUEST [Chat Length: {len(request.history)}] ---")
            ans=await model_routing(prompt,model,session_id)
            if ans=="no":
                 clean_memory()
                 return {
                            "stateUpdationObject":[],
                            "valid":True
                        }
            full_text = ""
            if(model == "Qwen3.5-9B-Q4_K_M" or model == "/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf" or model == "/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"):
                for output in ans:
                    if shutting_down:
                        print("[SYSTEM] Generation interrupted")
                        break
                    token = output['choices'][0]['text']
                    sys.stdout.write(token)
                    sys.stdout.flush()
                    full_text += token

                print("\n------------------------------------------------\n")
            else:
                 full_text="<think>"+ans[0]+"</think>"+ans[1]
        finally:
            current_generation=False
    
    thought, answer = parse_deepseek_response(full_text)
    output_state_updation_object=[]
    try:
        output_state_updation_object=extract_json_from_markdown(answer)
    except json.JSONDecodeError as e:
        print(f"json parsing error in [generate_working_memory]:\n {e}")
    clean_memory()
    return {
        "stateUpdationObject":output_state_updation_object,
        "valid":True
    }

@app.post("/reasoning")
async def reasoning(request:ReasoningRequest):
    print(f"[entered-reasoning]")
    global llm,current_generation,shutting_down
    if shutting_down:
        raise HTTPException(status_code=503,detail="py server shut down")
    model=request.model
    # Safety Check
    if model in local_models:
        load_model(model)
        if llm is None:
            clean_memory()
            return {
                "valid":False
            }
    with llm_lock:
        current_generation=True
        try:
            state=request.state
            feedback=request.feedback
            session_id=request.sessionId
            json_state=state.model_dump_json()
            pre_prompt = make_reasoning_prompt(json_state,feedback)
            if(model == "Qwen3.5-9B-Q4_K_M" or model == "/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf" or model == "/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"):
                prompt = convert_to_qwen_styled_prompt(pre_prompt)
            else:
                 prompt=pre_prompt
            print("prompt:",prompt)
            # print(f"\n--- NEW REQUEST [Chat Length: {len(request.history)}] ---")
            ans=await model_routing(prompt,model,session_id)
            if ans=="no":
                 clean_memory()
                 return {
                            "stateUpdationObject":[],
                            "valid":True
                        }
            full_text = ""
            if(model == "Qwen3.5-9B-Q4_K_M" or model == "/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf" or model == "/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"):
                for output in ans:
                    if shutting_down:
                        print("[SYSTEM] Generation interrupted")
                        break
                    token = output['choices'][0]['text']
                    sys.stdout.write(token)
                    sys.stdout.flush()
                    full_text += token

                print("\n------------------------------------------------\n")
            else:
                 full_text="<think>"+ans[0]+"</think>"+ans[1]
        finally:
            current_generation=False
    
    thought, answer = parse_deepseek_response(full_text)
    output_state_updation_object=[]
    try:
        output_state_updation_object=extract_json_from_markdown(answer)
    except json.JSONDecodeError as e:
        print(f"json parsing error in [generate_working_memory]:\n {e}")
    clean_memory()
    return {
        "stateUpdationObject":output_state_updation_object,
        "valid":True
    }

@app.post("/interpret-output")
async def interpret_output(request:MakeLogRequest):
    global llm
    
    # Safety Check
    if llm is None:
        return{
            "valid":False
        }
    state=request.state
    json_state=state.model_dump_json()
    prompt = make_log_prompt()
    
    # print(f"\n--- NEW REQUEST [Chat Length: {len(request.history)}] ---")

    # Stream to stdout for debugging
    if MODEL_PATH=="/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf":
                stream = llm(
                    prompt,
                    max_tokens=MAX_TOKENS,
                    temperature=TEMPERATURE,
                    stop=["<|im_end|>", "# END OF OUTPUT #"],
                    stream=True,
                    grammar=Grammer
                )
    elif MODEL_PATH=="/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf":
        stream = llm(
            prompt,
            max_tokens=MAX_TOKENS,
            temperature=TEMPERATURE,
            stop=["<|im_end|>"],
            stream=True,
            grammar=Grammer
        )
    else:
        print("models other than qwen/deepseek not supported yet")
        return {
            "stateUpdationObject":[],
            "valid":True
        }

    full_text = ""
    for output in stream:
        token = output['choices'][0]['text']
        sys.stdout.write(token)
        sys.stdout.flush()
        full_text += token

    print("\n------------------------------------------------\n")
    
    thought, answer = parse_deepseek_response(full_text)
    output_state_updation_object=[]
    try:
        output_state_updation_object=extract_json_from_markdown(answer)
    except json.JSONDecodeError as e:
        print(f"json parsing error in [interpret_output]:\n {e}")
    return {
        "stateUpdationObject":output_state_updation_object,
        "valid":True
    }

@app.post("/update-working-memory")
async def update_working_memory(request:UpdateWorkingMemoryRequest): #keeps size of working memory in check
    global llm
    
    # Safety Check
    if llm is None:
        return{
            "valid":False
        }
    state=request.state
    json_state=state.model_dump_json()
    prompt = make_update_working_memory_prompt()
    
    # print(f"\n--- NEW REQUEST [Chat Length: {len(request.history)}] ---")

    # Stream to stdout for debugging
    if MODEL_PATH=="/home/harsh/RAG/models/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf":
                stream = llm(
                    prompt,
                    max_tokens=MAX_TOKENS,
                    temperature=TEMPERATURE,
                    stop=["<|im_end|>", "# END OF OUTPUT #"],
                    stream=True,
                    grammar=Grammer
                )
    elif MODEL_PATH=="/home/harsh/RAG/models/DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf":
        stream = llm(
            prompt,
            max_tokens=MAX_TOKENS,
            temperature=TEMPERATURE,
            stop=["<|im_end|>"],
            stream=True,
            grammar=Grammer
        )
    else:
        print("models other than qwen/deepseek not supported yet")
        return {
            "stateUpdationObject":[],
            "valid":True
        }

    full_text = ""
    for output in stream:
        token = output['choices'][0]['text']
        sys.stdout.write(token)
        sys.stdout.flush()
        full_text += token

    print("\n------------------------------------------------\n")
    
    thought, answer = parse_deepseek_response(full_text)
    output_state_updation_object=[]
    try:
        output_state_updation_object=extract_json_from_markdown(answer)
    except json.JSONDecodeError as e:
        print(f"json parsing error in [update_working_memory]:\n {e}")
    return {
        "stateUpdationObject":output_state_updation_object,
        "valid":True
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT)