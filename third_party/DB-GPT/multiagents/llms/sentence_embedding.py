import os
import time
from openai import OpenAI
from sentence_transformers import SentenceTransformer
from typing import List


def _load_sentence_embedder():
    local_path = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                              "localized_llms/sentence_embedding/sentence-transformer")
    model_path = local_path if os.path.isdir(local_path) else "sentence-transformers/all-mpnet-base-v2"
    return SentenceTransformer(model_path)


#def sentence_embedding(sentence: str, model: str = "text-embedding-ada-002"):
def sentence_embedding(sentence: str, model: str = "sentence-transformer") -> List[float]:

    if model == "sentence-transformer":

        embedder = _load_sentence_embedder()

        embedding = embedder.encode(sentence, convert_to_numpy=True).tolist()

    elif model == "text-embedding-ada-002":
        api_key = os.environ.get("OPENAI_API_KEY")

        client = OpenAI(api_key=api_key)
        timeout=10
        ok = 0
        while timeout>0:
            try:
                response = client.embeddings.create(input=[sentence], model=model)
                ok = 1
                break
            except Exception as e:
                time.sleep(.01)
                timeout -= 1

        if ok == 0:
            raise Exception("Failed to get response from API!")
        
        embedding = response.data[0].embedding

        # payload = {
        #     "input": [sentence],
        #     "model": model
        # }
        # url = "https://api.aiaiapi.com/v1/embeddings"
        # headers = {
        #     "Content-Type": "application/json",
        #     "Authorization": "Bearer " + api_key
        # }

        # timeout=10
        # ok = 0
        # while timeout>0:
        #     try:
        #         response = requests.post(url, json=payload, headers=headers)
        #         ok = 1
        #         break
        #     except Exception as e:
        #         time.sleep(.01)
        #         timeout -= 1
        
        # if ok == 0:
        #     raise Exception("Failed to get response from openai API!")

        # embedding = json.loads(response.text)['data'][0]['embedding']
        
    return embedding
