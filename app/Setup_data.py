from app import chat_store, rag
from app.seed import seed


def main():
    seed()
    print("policy chunks indexed:", rag.build_index())
    chat_store.init()
    print("setup complete")


if __name__ == "__main__":
    main()