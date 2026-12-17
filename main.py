#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文件名: main.py
作者: ZZS
项目: LlmProject
创建日期: 2026/2/6
描述: 
"""
import json

from a2a_client import SERVICES, agent_card
from intent import recognize_intent
from coordinator import route

from config import Config
from create_logger import logger

conf = Config()

# 初始化全局变量，用于模拟会话状态
messages = []  # 存储对话历史消息列表，每个元素为字典{"role": "user/assistant", "content": "消息内容"}
llm = None  # 大语言模型实例
conversation_history = ""  # 存储整个对话历史字符串，用于意图识别


# 初始化相关组件，此部分在脚本启动时执行一次
def initialize_system():
    """
    初始化系统组件，包括 LLM 和会话状态
    核心逻辑：加载配置创建 LLM，专家服务通过 A2A HTTP 接口按需调用
    """
    global llm, conversation_history
    # 加载配置并创建LLM
    llm = conf.chat_model()

    # 初始化对话历史为空字符串
    conversation_history = ""

# 意图识别agent
def intent_agent(user_input):
    return recognize_intent(llm, user_input, conversation_history)

# 处理用户输入的核心函数
# 此函数模拟Streamlit的输入处理逻辑，包括意图识别、路由和响应生成
def process_user_input(prompt):
    """
    处理用户输入：识别意图、调用代理、生成响应
    核心逻辑：使用LLM进行意图识别，按意图调用专家服务或检索旅行资料
    """
    global messages, conversation_history, llm
    # 添加用户消息到历史
    messages.append({"role": "user", "content": prompt})
    conversation_history += f"\nUser: {prompt}"

    print("正在分析您的意图...")
    try:
        response = route(prompt, intent_agent(prompt), conversation_history, llm)
        conversation_history += f"\nAssistant: {response}"

        # 输出助手响应（模拟Streamlit的显示）
        print(f"\n助手回复：\n{response}\n")  # 打印响应
        # 添加到消息历史
        messages.append({"role": "assistant", "content": response})

    except json.JSONDecodeError as json_err:
        # 处理JSON解析错误
        logger.error(f"意图识别JSON解析失败")
        error_message = f"意图识别JSON解析失败：{str(json_err)}。请重试。"
        print(f"\n助手回复：\n{error_message}\n")  # 打印错误
        messages.append({"role": "assistant", "content": error_message})
    except Exception as e:
        # 处理其他异常
        logger.error(f"处理异常: {str(e)}")
        error_message = f"处理失败：{str(e)}。请重试。"
        print(f"\n助手回复：\n{error_message}\n")  # 打印错误
        messages.append({"role": "assistant", "content": error_message})


# 显示代理卡片信息
# 此函数模拟Streamlit的右侧Agent Card，打印代理详情
def display_agent_cards():
    """
    显示所有代理的卡片信息，包括技能、描述、地址和状态
    核心逻辑：遍历专家服务，读取并打印 A2A 卡片内容
    """
    print("\n🛠️ Agent Cards:")
    for agent_name, (label, agent_url) in SERVICES.items():
        card = agent_card(agent_name)
        skills = card.get("skills") or []
        print(f"\n--- Agent: {agent_name} ---")
        print(f"技能: {[skill.get('name', '') for skill in skills]}")
        print(f"描述: {card.get('description', '')}")
        print(f"地址: {agent_url}")
        print("状态: 已获取服务卡片" if skills else "状态: 未获取服务卡片")

# 主函数：脚本入口
# 初始化系统并进入交互循环
if __name__ == "__main__":
    # 初始化系统
    initialize_system()
    print("🤖 基于A2A的VoyageMind（智途）旅行智能助手")
    print("欢迎体验智能对话！输入问题，按回车提交；输入'quit'退出；输入'cards'查看代理卡片。")

    # 显示初始代理卡片
    display_agent_cards()

    # 交互循环：模拟Streamlit的连续输入
    while True:
        # 获取用户输入
        prompt = input("\n请输入您的问题: ").strip()
        if prompt.lower() == 'quit':
            print("感谢使用VoyageMind（智途）！再见！")
            break
        elif prompt.lower() == 'cards':  # 查看卡片条件
            display_agent_cards()  # 重新显示卡片
            continue
        elif not prompt:  # 空输入跳过
            continue
        else:
            # 处理输入
            process_user_input(prompt)  # 调用核心处理函数

    # 脚本结束时打印页脚信息
    print("\n---")
    print("基于Agent2Agent的旅行助手系统 v2.0")