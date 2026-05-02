from langchain_ollama import ChatOllama


def main():
    # 初始化模型
    llm = ChatOllama(
        model="qwen3.5:4b",
        temperature=0.8,
    )

    question = "你好，能否介绍一下你自己吗？"
    print(f"用户: {question}")

    response = llm.invoke(question)
    print(f"响应: {response.content}")


if __name__ == "__main__":
    main()
