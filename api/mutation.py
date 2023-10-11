from ariadne import convert_kwargs_to_snake_case
from langchain.vectorstores import Chroma
from langchain.embeddings import OpenAIEmbeddings
from langchain.text_splitter import RecursiveCharacterTextSplitter
import os

from openai.error import RateLimitError

os.environ["OPENAI_API_KEY"] = "REDACTED_OPENAI_KEY_1"


@convert_kwargs_to_snake_case
def create_embedding(obj, info, document):
    arr_docs = [document]
    text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
    texts = text_splitter.create_documents(arr_docs)
    persist_directory = 'db'

    embedding = OpenAIEmbeddings()

    vectordb = Chroma.from_documents(documents=texts,
                                     embedding=embedding,
                                     persist_directory=persist_directory)

    vectordb.persist()

    return {
        "success": True,
        "errors": []
    }
