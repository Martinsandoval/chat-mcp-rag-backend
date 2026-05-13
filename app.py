from api import app
from ariadne import load_schema_from_path, make_executable_schema, \
    graphql_sync, snake_case_fallback_resolvers, ObjectType
from flask import request, jsonify

from api.mutation import create_embedding, create_embeddings_from_project, get_answer_for_question_and_create_file
from api.query import get_suggestion_for_text, get_code_solution_for_question
import api.upload        # registers POST /upload and GET /upload/status
import api.auth          # registers GET /auth/* routes
import api.drive_data    # registers GET|POST /drive/* routes
import api.drive_logs    # registers SSE /drive/folders/<id>/stream-logs
import api.linkedin      # registers GET /linkedin/conversations
import tools             # triggers @register on every tool in tools/
import api.orchestrator  # registers POST /chat

from database import db
import database.models   # ensure all models are registered before create_all

with app.app_context():
    db.create_all()

query = ObjectType("Query")
mutation = ObjectType("Mutation")

mutation.set_field("createEmbedding", create_embedding)
mutation.set_field("createEmbeddingsFromProject", create_embeddings_from_project)
mutation.set_field("getAnswerForQuestionAndCreateFile", get_answer_for_question_and_create_file)

query.set_field("getSuggestionForText", get_suggestion_for_text)
query.set_field("getCodeSolutionForQuestion", get_code_solution_for_question)

type_defs = load_schema_from_path("schema.graphql")
schema = make_executable_schema(
    type_defs, query, mutation, snake_case_fallback_resolvers
)


@app.route("/graphql", methods=["POST"])
def graphql_server():
    data = request.get_json()
    success, result = graphql_sync(
        schema,
        data,
        context_value=request,
        debug=app.debug
    )
    status_code = 200 if success else 400
    return jsonify(result), status_code


if __name__ == '__main__':
    app.run(threaded=True)

