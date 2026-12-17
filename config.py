#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文件名: config.py
作者: ZZS
项目: LlmProject
创建日期: 2026/1/17
描述: 
"""

import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# 项目根目录
project_root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')

# 生产环境
env = "prod"
# 开发环境
# env = "dev"
# 预生产环境
# env = "pre_prod"



class MissingDeepSeekKey(ValueError):
    pass


class Config:

    def __init__(self):
        # 大模型配置
        self.deepseek = os.getenv("SMARTVOYAGE_PROVIDER", "").lower() == "deepseek"
        self.anthropic = not self.deepseek and bool(os.getenv("CUSTOM_BASE_URL"))
        self.cloud = self.deepseek or self.anthropic
        if self.deepseek:
            self.base_url = "https://api.deepseek.com"
            self.api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
            self.model_name = os.getenv("DEEPSEEK_MODEL") or "deepseek-flash"
        elif self.anthropic:
            self.base_url = os.environ["CUSTOM_BASE_URL"].rstrip("/")
            self.api_key = os.environ["CUSTOM_API_KEY"]
            self.model_name = os.environ["CUSTOM_MODEL"]
        else:
            self.base_url = os.getenv("SMARTVOYAGE_BASE_URL", "http://localhost:11434/v1")
            self.api_key = os.getenv("SMARTVOYAGE_API_KEY", "ollama")
            self.model_name = os.getenv("SMARTVOYAGE_MODEL", "qwen2.5:3b")

        # 数据库配置
        self.host = 'localhost'
        self.user = 'root'
        self.password = 'root'
        self.database = 'travel_rag'

        # 日志配置
        self.log_file = os.getenv('VOYAGE_LOG', os.path.join(os.path.dirname(__file__), 'logs', 'app.log'))

        # 票务查询的12306接口地址
        self.url_123 = ""

        self.intent = {
            "weather":"WeatherQueryAssistant",
            "flight":"TicketQueryAssistant",
            "train":"TicketQueryAssistant",
            "concert":"TicketQueryAssistant",
            "order":"TicketOrderAssistant"
        }

        self.temperature = 0.1


    def chat_model(self, *, temperature=None, **options):
        options.setdefault("model", self.model_name)
        options["base_url"] = self.base_url
        options["temperature"] = self.temperature if temperature is None else temperature
        if self.anthropic:
            from langchain_anthropic import ChatAnthropic

            if os.getenv("CUSTOM_AUTH_MODE", "bearer").lower() == "bearer":
                options["auth_token"] = self.api_key
            else:
                options["api_key"] = self.api_key
            if os.getenv("SMARTVOYAGE_COMPACT") == "1":
                options.setdefault("max_tokens", 900)
            return ChatAnthropic(thinking={"type": "disabled"}, **options)

        if self.deepseek:
            if not self.api_key:
                raise MissingDeepSeekKey("请在项目 .env 填写 DEEPSEEK_API_KEY 并重启服务。")
            options.setdefault("extra_body", {"thinking": {"type": "disabled"}})
            options.setdefault("timeout", 60)
            options.setdefault("max_retries", 1)
            options["use_responses_api"] = False
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(api_key=self.api_key, **options)

    def get_mysql_config(self,env):
        """
        通过不同的环境获取不同的数据库配置
        :return:
        """
        if env == 'prod':
            # 数据库配置 生产
            self.host = 'localhost'
            self.user = 'root'
            self.password = 'root'
            self.database = 'travel_rag'
        elif env == 'dev':
            # 数据库配置 开发
            self.host = 'localhost1'
            self.user = 'root1'
            self.password = 'root1'
            self.database = 'travel_rag'
        elif env == 'test':
            # 数据库配置 测试
            self.host = 'localhost2'
            self.user = 'root2'
            self.password = 'root2'
            self.database = 'travel_rag'
        else:
            # 数据库配置 预生产
            self.host = 'localhost3'
            self.user = 'root3'
            self.password = 'root3'
            self.database = 'travel_rag'

        return self.host, self.user, self.password, self.database


if __name__ == '__main__':
    print(Config().log_file)
    print(Config().get_mysql_config(env))
    # ('localhost', 'root', 'root', 'travel_rag')
    # ('localhost', 'root2', 'root2', 'travel_rag')