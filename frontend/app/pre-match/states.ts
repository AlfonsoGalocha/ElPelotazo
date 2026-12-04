export const states: Record<string,string> = {
  pending_open:"Pendiente de apertura", evaluating:"En evaluación", awaiting_close:"Cierre pendiente de verificación",
  provisional:"Provisional", improved:"Mejorada", market_replaced:"Mercado sustituido", deteriorated:"Deteriorada",
  frozen:"Congelada", no_selection:"Sin selección válida", unavailable:"Partido no disponible",
};

export const protocols: Record<string,string> = {
  original_5h:"Control de cinco horas", early_12h:"Captura anticipada",
  dynamic_12h_3h30:"Selección dinámica", historical_best:"Mejor cuota histórica · teórico",
};
