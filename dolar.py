import http.client
import json 

def obtener_tasa_dolar(): 
    conn = http.client.HTTPSConnection("ve.dolarapi.com")
    conn.request("GET", "/v1/dolares/oficial")
    response = conn.getresponse()
    result = response.read()
    resultado_decode = result.decode("utf-8")  

    diccionario_json = json.loads(resultado_decode) 
    tasa = diccionario_json['promedio'] 
    return tasa  

def obtener_tasa_eur(): 
    conn = http.client.HTTPSConnection("api.dolarvzla.com")
    conn.request("GET", "/public/exchange-rate")
    response = conn.getresponse()
    result = response.read()
    resultado_decode = result.decode("utf-8")  

    diccionario_json = json.loads(resultado_decode) 
    tasa = diccionario_json['current']['eur'] 
    return tasa  

