from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import HuggingFaceEmbeddings

PERSIST_DIRECTORY = "db"
_EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def retrieve(query: str, k: int = 4) -> str:
    """Return the top-k relevant document chunks for a query."""
    embedding = HuggingFaceEmbeddings(model_name=_EMBED_MODEL)
    vectordb = Chroma(persist_directory=PERSIST_DIRECTORY, embedding_function=embedding)
    docs = vectordb.similarity_search(query, k=k)

    if not docs:
        return "No relevant documents found in the knowledge base."

    return "\n\n---\n\n".join(
        f"[Source: {doc.metadata.get('source', 'unknown')}]\n{doc.page_content}"
        for doc in docs
    )
