from typing import Dict, Any


class SessionStore:
	def __init__(self) -> None:
		self._data: Dict[int, Dict[str, Any]] = {}

	def get(self, user_id: int) -> Dict[str, Any]:
		if user_id not in self._data:
			self._data[user_id] = {}
		return self._data[user_id]

	def set(self, user_id: int, key: str, value: Any) -> None:
		session = self.get(user_id)
		session[key] = value
