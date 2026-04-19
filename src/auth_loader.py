import importlib.util
import os
from typing import Any, Dict, List


class AuthModuleExecutor:
    """Executor dinâmico com validação de contrato obrigatória."""

    @staticmethod
    def execute(module_path: str, method_name: str, params: Dict[str, Any]) -> Any:
        """Importa e executa o método dinâmico."""
        if not os.path.exists(module_path):
            raise FileNotFoundError(f"Módulo não encontrado: {module_path}")

        spec = importlib.util.spec_from_file_location("dynamic_mod", module_path)
        module = importlib.util.module_from_spec(spec)
        if spec.loader:
            spec.loader.exec_module(module)

        func = getattr(module, method_name)
        return func(**params)

    @classmethod
    def resolve_api_auth(cls, section_data: Dict[str, Any], errors: List[str]) -> Dict[str, Any]:
        """
        Garante o contrato Fail-Fast para a API:
        Exige RSA_PRIVATE, USER_ID e INTEGRATION_KEY no bloco 'return'.
        """
        m_return = section_data.get('return', {})
        required = ['RSA_PRIVATE', 'USER_ID', 'INTEGRATION_KEY']

        for key in required:
            if key not in m_return:
                errors.append(f"[api_credentials] Contrato Violado: Chave de retorno '{key}' não mapeada.")

        return cls._process(section_data, "api_credentials", errors)

    @classmethod
    def resolve_db_auth(cls, section_data: Dict[str, Any], errors: List[str]) -> Dict[str, Any]:
        """
        Garante o contrato Fail-Fast para o Banco de Dados:
        Exige CONNECTION_STRING no bloco 'return'.
        """
        m_return = section_data.get('return', {})
        if 'CONNECTION_STRING' not in m_return:
            errors.append(f"[db_auth_module] Contrato Violado: Chave de retorno 'CONNECTION_STRING' não mapeada.")

        return cls._process(section_data, "db_auth_module", errors)

    @classmethod
    def _process(cls, data: Dict[str, Any], name: str, errors: List[str]) -> Dict[str, Any]:
        """Lógica comum de extração e execução com verificação de atributos reais."""
        module = data.get('module')
        method = data.get('method')
        m_return = data.get('return', {})

        if not module or not method:
            errors.append(f"[{name}] Tags 'module' e 'method' são obrigatórias.")
            return {}

        try:
            # 1. Executa o módulo dinâmico
            instance = cls.execute(module, method, data.get('params', {}))

            # 2. Validação Profunda: Verifica se os atributos mapeados REALMENTE existem no objeto retornado
            if instance and m_return:
                for label, attr_name in m_return.items():
                    if not hasattr(instance, str(attr_name)):
                        errors.append(
                            f"[{name}] O método '{method}' retornou um objeto sem o atributo '{attr_name}' (mapeado como '{label}').")

            return {"instance": instance, "return_map": m_return}
        except Exception as e:
            errors.append(f"[{name}] Erro crítico na carga: {str(e)}")
            return {}