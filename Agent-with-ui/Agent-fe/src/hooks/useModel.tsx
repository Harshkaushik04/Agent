import { useContext } from "react";
import { modelContext } from "../context/ModelContextProvider";
import * as CustomTypes from '../types'
export function useModel():CustomTypes.modelContextType{
    const context=useContext(modelContext)
    if(!context){
        throw new Error("model context is of null type")
    }
    return context;
}
