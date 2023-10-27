from ariadne import convert_kwargs_to_snake_case
import os
from langchain.vectorstores import Chroma
from langchain.embeddings import OpenAIEmbeddings
from langchain.llms import OpenAI
from langchain.chains import RetrievalQA
from langchain.chat_models import ChatOpenAI
from langchain.chains import ConversationalRetrievalChain
from utils.process import write_code_from_response

os.environ["OPENAI_API_KEY"] = 'REDACTED_OPENAI_KEY_2'


@convert_kwargs_to_snake_case
def get_suggestion_for_text(obj, info, text):
    persist_directory = 'db'
    embedding = OpenAIEmbeddings()

    vectordb = Chroma(persist_directory=persist_directory,
                      embedding_function=embedding)

    retriever = vectordb.as_retriever(search_kwargs={"k": 2})

    qa_chain = RetrievalQA.from_chain_type(llm=OpenAI(),
                                           chain_type="stuff",
                                           retriever=retriever,
                                           return_source_documents=True)

    llm_response = qa_chain(text)
    result = llm_response['result']

    return {
        "result": result,
        "errors": []
    }

@convert_kwargs_to_snake_case
def get_answer_for_question(obj, info, question, create_file, directory_path, filename="archivo"):
    persist_directory = 'db_code'
    embedding = OpenAIEmbeddings()

    vectordb = Chroma(persist_directory=persist_directory,
                      embedding_function=embedding)

    retriever = vectordb.as_retriever(search_kwargs={"k": 2})

    model = ChatOpenAI(model='gpt-3.5-turbo')
    qa = ConversationalRetrievalChain.from_llm(model, retriever=retriever)

    chat_history = []

    result = qa({"question": question, "chat_history": chat_history})

    if create_file:
        code_result = write_code_from_response(result['answer'], directory_path, filename)
        if code_result == 1:
            return {
                "result": f"File '{filename}' successfully created in '{directory_path}'",
                "errors": []
            }

    return {
            "result": result['answer'],
            "errors": []
        }