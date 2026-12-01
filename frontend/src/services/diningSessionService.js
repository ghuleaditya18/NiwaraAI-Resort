import api from "./api";

export const getActiveDiningSessionForTable = async (tableId) => {
  const response = await api.get(`/api/dining-sessions/by-table/${tableId}`);
  return response.data;
};

export const getDiningSession = async (sessionId) => {
  const response = await api.get(`/api/dining-sessions/${sessionId}`);
  return response.data;
};

export const createDiningSessionBill = async (sessionId, gstRate) => {
  const response = await api.post(`/api/dining-sessions/${sessionId}/bill`, {
    gst_rate: gstRate,
  });
  return response.data;
};

export const recordDiningSessionPayment = async (sessionId, paymentData) => {
  const response = await api.post(`/api/dining-sessions/${sessionId}/payments`, paymentData);
  return response.data;
};

export const closeDiningSession = async (sessionId) => {
  const response = await api.post(`/api/dining-sessions/${sessionId}/close`);
  return response.data;
};

export const cancelDiningSession = async (sessionId) => {
  const response = await api.post(`/api/dining-sessions/${sessionId}/cancel`);
  return response.data;
};
